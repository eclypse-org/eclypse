# pylint: disable=protected-access
"""Module for the local simulator of the simulation.

The local simulator is the main component of the simulation, responsible for managing
the simulation state, the events, and the execution flows.
"""

from __future__ import annotations

import asyncio
import os
import random as rnd
from enum import (
    Enum,
    auto,
)
from threading import (
    Event,
    Thread,
)
from typing import (
    TYPE_CHECKING,
)

from eclypse.placement import PlacementManager
from eclypse.utils._logging import (
    format_log_kv,
    logger,
    print_exception,
)
from eclypse.utils.constants import (
    DRIVING_EVENT,
    FLOAT_EPSILON,
    RND_SEED,
    START_EVENT,
    STOP_EVENT,
)
from eclypse.workflow.event import EventRole

from .reporter import SimulationReporter

if TYPE_CHECKING:
    from eclypse.graph import (
        Application,
        Infrastructure,
    )
    from eclypse.placement import (
        Placement,
        PlacementView,
    )
    from eclypse.placement.strategies import PlacementStrategy
    from eclypse.simulation.config import SimulationConfig
    from eclypse.utils._logging import Logger
    from eclypse.workflow.event import EclypseEvent


class Simulator:
    """The Simulator class is used to manage the events during the simulation."""

    def __init__(
        self,
        infrastructure: Infrastructure,
        simulation_config: SimulationConfig,
    ):
        """Initialize the Simulator object.

        Args:
            infrastructure (Infrastructure): The infrastructure to simulate.
            simulation_config (SimulationConfig): The simulation configuration.
        """
        rnd.seed(os.getenv(RND_SEED))

        self._config = simulation_config
        self._logger = logger
        if self._config.events is None:
            raise RuntimeError(
                "Simulation events must be resolved before simulator init."
            )
        if self._config.path is None:
            raise RuntimeError(
                "Simulation path must be resolved before simulator init."
            )
        if self._config.reporters is None:
            raise RuntimeError(
                "Simulation reporters must be resolved before simulator init."
            )

        self._infrastructure = infrastructure
        self._manager = PlacementManager(
            infrastructure=self._infrastructure,
            default_strategy=self._config.default_strategy,
        )

        self._events: dict[str, EclypseEvent] = {
            event.name: event for event in self._config.events
        }
        for event in self._events.values():
            event.attach_simulator(self)
            event.trigger_bucket.prepare()

            # Simulation state
        self._event_loop: asyncio.AbstractEventLoop = asyncio.new_event_loop()
        self._events_queue: asyncio.Queue = asyncio.Queue()
        self._steps_completed = 0
        self._runtime_error: Exception | None = None
        self._ordered_events = tuple(
            sorted(
                self._events.values(),
                key=lambda event: event.role is EventRole.EVENT,
            )
        )

        self.thread: Thread = Thread(target=_run_loop, args=(self,), daemon=True)
        self._status: SimulationState = SimulationState.IDLE
        self._finished: Event = Event()
        self._finished.set()
        self._stop_requested = False

        # Reporting
        self._reporter: SimulationReporter = SimulationReporter(
            report_path=self._config.path,
            reporters=self._config.reporters,
            chunk_size=self._config.report_chunk_size,
        )

    def trigger(self, event_name: str, *, count: int = 1):
        """Triggers an external event.

        This method overrides the timeout and the max_calls parameters,
        scheduling the event's execution.

        Args:
            event_name (str): The name of the event to trigger.
            count: Number of activations to request.

        Returns:
            dict[str, Any] | None: The result of the events activated on the \
                given event.
        """
        event = self._events[event_name]
        event.trigger_bucket._manual_activation += count

    def start(self):
        """Start the simulation.

        Args:
            **kwargs: The additional arguments to pass to the start event.
        """
        self._finished.clear()
        self._stop_requested = False
        self._status = SimulationState.RUNNING
        self.thread.start()

    def stop(self):
        """Stop the simulation."""
        if self._status == SimulationState.IDLE or self._stop_requested:
            return

        self._stop_requested = True
        stop_event = self.enqueue_event(STOP_EVENT)
        try:
            asyncio.run_coroutine_threadsafe(stop_event, self._event_loop)
        except RuntimeError:
            stop_event.close()
            self._stop_requested = False
            # Automatic shutdown can finish between the state check and scheduling.
            if not self._finished.is_set():
                raise

    async def enqueue_event(self, event_name: str, triggered_by: str | None = None):
        """Enqueue an event to be processed by the simulation.

        Args:
            event_name (str): The name of the event to enqueue.
            triggered_by (str | None, optional): The name of the event that
                triggered this event. Defaults to None.
        """
        await self._events_queue.put(
            {"event_name": event_name, "triggered_by": triggered_by}
        )
        c_type = self._events[event_name].type
        self.logger.trace(
            (f"[{c_type}]" if c_type else "[event]")
            + " Enqueued event | "
            + format_log_kv(
                name=event_name,
                triggered_by=triggered_by,
                queue=self._events_queue.qsize(),
            )
        )

        if event_name == STOP_EVENT:
            self._status = SimulationState.STOPPING

        if not self._events[event_name].is_post_event:
            for curr_evt in self._ordered_events:
                if curr_evt.name != event_name and curr_evt._trigger(
                    self._events[event_name]
                ):
                    await self.enqueue_event(curr_evt.name, triggered_by=event_name)

        if event_name == DRIVING_EVENT:
            # This marker follows the driving event and its queued descendants.
            await self._events_queue.put(None)

    def get_steps_completed(self) -> int:
        """Return the number of fully processed driving events."""
        return self._steps_completed

    async def run(self):
        """Run the simulation."""
        try:
            await self._reporter.start(self._event_loop)
            await self.enqueue_event(START_EVENT)
            await self._process_events()
        except Exception as exc:
            self._runtime_error = self._runtime_error or exc
            raise
        finally:
            await self._finalize_shutdown()

    async def _process_events(self):
        while self.status == SimulationState.RUNNING or (
            self.status == SimulationState.STOPPING and not self._events_queue.empty()
        ):
            try:
                if self.status == SimulationState.RUNNING:
                    for event in self._events.values():
                        if event._trigger():
                            await self.enqueue_event(event.name)

                try:
                    if self.status == SimulationState.STOPPING:
                        event_meta = self._events_queue.get_nowait()
                    else:
                        event_meta = await asyncio.wait_for(
                            self._events_queue.get(), timeout=FLOAT_EPSILON
                        )
                except (asyncio.QueueEmpty, TimeoutError):
                    continue
                if event_meta is None:
                    self._steps_completed += int(self._runtime_error is None)
                else:
                    await self.fire(**event_meta)
            except Exception as exc:
                await self._handle_event_error(exc)
            finally:
                await asyncio.sleep(FLOAT_EPSILON)

    async def _handle_event_error(self, exc: Exception):
        if not self._config.strict_runtime and isinstance(
            exc, (asyncio.QueueEmpty, TimeoutError)
        ):
            return
        self._runtime_error = self._runtime_error or exc
        print_exception(exc, self.__class__.__name__, self.logger)
        if self.status != SimulationState.STOPPING:
            await self.enqueue_event(STOP_EVENT)

    async def fire(
        self,
        event_name: str,
        triggered_by: str | None = None,
    ):
        """Fire the event."""
        event = self._events[event_name]
        trigger_event = self._events[triggered_by] if triggered_by else None
        event._fire(trigger_event)
        if trigger_event is not None and event.is_metric:
            await self._reporter.report(
                event_name=trigger_event.name,
                event_idx=trigger_event.n_calls,
                callback=event,
            )

    def wait(self, timeout: float | None = None):
        """Wait for the simulation to finish.

        Args:
            timeout (float | None, optional): The maximum time to wait for the
                simulation to finish. Defaults to None, meaning indefinite wait.

        Raises:
            RuntimeError: The reporter failed, or strict runtime mode detected
                an event or shutdown failure.
        """
        if not self._finished.wait(timeout=timeout):
            return
        if self._config.strict_runtime and self._runtime_error is not None:
            raise RuntimeError(
                f"Simulation failed: {self._runtime_error}"
            ) from self._runtime_error
        if self._reporter.error is not None:
            raise RuntimeError(
                f"Simulation report is incomplete: {self._reporter.error}"
            )

    async def _finalize_shutdown(self):
        """Ensure background work is flushed and completion is signalled."""
        try:
            await self._reporter.stop()
        except Exception as exc:
            self._runtime_error = self._runtime_error or exc
            raise
        finally:
            self._status = SimulationState.IDLE
            self._stop_requested = False
            self._finished.set()

    def register(
        self,
        application: Application,
        placement_strategy: PlacementStrategy | None = None,
    ):
        """Include an application in the simulation.

        A placement strategy must be provided.

        Args:
            application (Application): The application to include.
            placement_strategy (PlacementStrategy): The placement strategy to use.
        """
        self._manager.register(application, placement_strategy)

    def audit(self):
        """Delegates the audit to the PlacementManager."""
        self._manager.audit()

    def enact(self):
        """Delegates the enact to the PlacementManager."""
        self._manager.enact()

    @property
    def infrastructure(self) -> Infrastructure:
        """Get the infrastructure of the simulation.

        Returns:
            Infrastructure: The infrastructure of the simulation.
        """
        return self._infrastructure

    @property
    def applications(self) -> dict[str, Application]:
        """Get the applications included in the simulation.

        Returns:
            dict[str, Application]: The dictionary of Applications.
        """
        return {p.application.id: p.application for p in self.placements.values()}

    @property
    def placements(self) -> dict[str, Placement]:
        """Get the placements of the applications in the simulation.

        Returns:
            dict[str, Placement]: The placements of the applications.
        """
        return self._manager.placements

    @property
    def placement_view(self) -> PlacementView:
        """Get the placement view of the simulation.

        Returns:
            PlacementView: The placement view of the simulation.
        """
        return self._manager.placement_view

    @property
    def logger(self) -> Logger:
        """Get the logger of the simulation.

        Returns:
            Logger: The logger of the simulation.
        """
        return self._logger.bind(id="Simulation")  # type: ignore[return-value]

    @property
    def status(self) -> SimulationState:
        """Get the state of the simulation.

        Returns:
            SimulationState: The state of the simulation.
        """
        return self._status


def _run_loop(simulator: Simulator):
    loop = simulator._event_loop
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(simulator.run())
    finally:
        loop.close()


class SimulationState(Enum):
    """The state of the simulation."""

    IDLE = auto()
    RUNNING = auto()
    STOPPING = auto()
