"""Module for the SimulationConfig class."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import (
    dataclass,
    field,
)
from datetime import timedelta
from pathlib import Path
from random import randint
from time import strftime
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    cast,
)

from eclypse.remote.bootstrap import RemoteBootstrap
from eclypse.report.metrics.defaults import get_default_metrics
from eclypse.report.reporters import get_default_reporters
from eclypse.simulation.runtime import (
    apply_runtime_env,
    build_runtime_env,
)
from eclypse.utils._logging import logger
from eclypse.utils.constants import (
    DRIVING_EVENT,
    STOP_EVENT,
)
from eclypse.utils.defaults import (
    DEFAULT_REPORT_BACKEND,
    DEFAULT_REPORT_CHUNK_SIZE,
    DEFAULT_REPORT_TYPE,
    JSON_REPORT_DIR,
    PARQUET_REPORT_DIR,
    TENSORBOARD_REPORT_DIR,
    get_default_sim_path,
)
from eclypse.workflow.event.defaults import get_default_events
from eclypse.workflow.event.role import EventRole
from eclypse.workflow.trigger import (
    PeriodicCascadeTrigger,
    PeriodicTrigger,
    ScheduledTrigger,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from eclypse.placement.strategies import PlacementStrategy
    from eclypse.report import FrameBackend
    from eclypse.report.reporter import Reporter
    from eclypse.utils._logging import Logger
    from eclypse.utils.types import (
        LogLevel,
        ReportBackend,
        ReportFormat,
    )
    from eclypse.workflow.event import EclypseEvent


@dataclass(slots=True)
class SimulationConfig:
    """Configuration object for a simulation runtime."""

    step_every_ms: Literal["manual", "auto"] | float | None = "auto"
    """Cadence of the driving event.

    ``"auto"`` continuously advances local simulations and resolves to manual mode for
    remote simulations. Use ``None`` or ``"manual"`` for explicit manual stepping, or
    pass a number for a millisecond cadence.
    """

    timeout: float | None = None
    """Maximum wall-clock duration of the simulation, in seconds."""

    max_steps: int | None = None
    """Maximum number of driving-event executions before the simulation stops."""

    reporters: dict[str, type[Reporter]] | None = None
    """Additional reporter classes keyed by their output format name."""

    events: list[EclypseEvent] | None = None
    """User-defined events registered before default events and metrics are added."""

    include_default_metrics: bool = False
    """Whether to append the built-in metrics to the configured event list."""

    seed: int | None = None
    """Random seed used by the simulation, generated automatically when omitted."""

    path: str | Path | None = None
    """Base output directory for logs and reports."""

    log_to_file: bool = False
    """Whether runtime logs should also be written to files under the output path."""

    log_level: LogLevel = "ECLYPSE"
    """Minimum logging level applied to the simulation runtime."""

    report_chunk_size: int = DEFAULT_REPORT_CHUNK_SIZE
    """Maximum number of buffered report rows written per reporter flush."""

    report_format: ReportFormat | None = None
    """Default output format used by metrics that do not override their report type."""

    report_backend: ReportBackend | FrameBackend | None = None
    """Backend used later to load generated reports through
    [Report][eclypse.report.report.Report]."""

    remote: bool | RemoteBootstrap = False
    """Whether to run in remote emulation mode, or the bootstrap to use for it."""

    default_strategy: PlacementStrategy | None = None
    """Default placement strategy used when ``Simulation.register`` gets none."""

    strict_runtime: bool = field(default=False, kw_only=True)
    """Confirm remote startup and surface event or shutdown failures to callers."""

    _runtime_prepared: bool = field(init=False, default=False, repr=False)

    def __post_init__(self):
        """Normalize permissive user input into a runtime-ready configuration."""
        self.seed = self.seed if self.seed is not None else randint(0, int(1e9))
        self.path = self._resolve_path(self.path)
        self.remote = self._resolve_remote(self.remote)
        self.step_every_ms = self._resolve_step_every_ms(
            self.step_every_ms,
            remote=self.remote is not None,
        )
        self.report_format = cast(
            "ReportFormat",
            (
                self.report_format
                if self.report_format is not None
                else DEFAULT_REPORT_TYPE
            ),
        )
        self.report_backend = cast(
            "ReportBackend | FrameBackend",
            (
                self.report_backend
                if self.report_backend is not None
                else DEFAULT_REPORT_BACKEND
            ),
        )
        self.events = self._build_events(self.events, self.include_default_metrics)
        self._apply_default_report_format(self.events)
        self.reporters = self._resolve_reporters(self.reporters, self.events)
        self._ensure_optional_dependencies()
        self._validate()

    def _build_events(
        self,
        events: list[EclypseEvent] | None,
        include_default_metrics: bool,
    ) -> list[EclypseEvent]:
        built_events = list(events) if events is not None else []
        built_events.extend(get_default_events(built_events))
        if include_default_metrics:
            built_events.extend(get_default_metrics())
        return built_events

    def _apply_default_report_format(self, events: list[EclypseEvent]):
        for event in events:
            if event.is_metric and event.report_types == [DEFAULT_REPORT_TYPE]:
                event.set_report_types([cast("str", self.report_format)])

    def _resolve_reporters(
        self,
        reporters: dict[str, type[Reporter]] | None,
        events: list[EclypseEvent],
    ) -> dict[str, type[Reporter]]:
        report_types = sorted(
            {
                rtype
                for event in events
                for rtype in event.report_types
                if event.role is not EventRole.EVENT
            }
        )
        if self.remote is not None:
            # the values pushed by the services do not fit the tabular formats
            report_types.append(JSON_REPORT_DIR)
        resolved_reporters = cast(
            "dict[str, type[Reporter]]",
            get_default_reporters(report_types),
        )
        resolved_reporters.update(reporters or {})
        return resolved_reporters

    def _ensure_optional_dependencies(self):
        if self.reporters is None:
            raise RuntimeError("Reporters must be resolved before dependency checks.")

        if TENSORBOARD_REPORT_DIR in self.reporters:
            _require_module("tensorboardX")
        if PARQUET_REPORT_DIR in self.reporters:
            _require_module("polars")
        if self.remote is not None:
            _require_module("ray")
        if self.report_backend == "pandas":
            _require_module("pandas")
        if self.report_backend in ("polars", "polars_lazy"):
            _require_module("polars")

    @staticmethod
    def _resolve_step_every_ms(
        step_every_ms: Literal["manual", "auto"] | float | None,
        *,
        remote: bool = False,
    ) -> float | None:
        if isinstance(step_every_ms, str) and step_every_ms == "manual":
            return None
        if isinstance(step_every_ms, str) and step_every_ms == "auto":
            return None if remote else 0.0
        if isinstance(step_every_ms, (float, int)) or step_every_ms is None:
            return step_every_ms
        raise ValueError("step_every_ms must be a float, 'manual', 'auto' or None.")

    @staticmethod
    def _resolve_path(path: str | Path | None) -> Path:
        base_path = get_default_sim_path() if path is None else Path(path)
        if base_path.exists():
            resolved = Path(f"{base_path}-{strftime('%Y%m%d_%H%M%S')}")
            logger.bind(id="SimulationConfig").info(
                f"Target path exists; writing to {resolved} instead"
            )
            return resolved
        return base_path

    @staticmethod
    def _resolve_remote(
        remote: bool | RemoteBootstrap,
    ) -> RemoteBootstrap | None:
        if isinstance(remote, RemoteBootstrap):
            return remote
        return RemoteBootstrap() if remote else None

    def _validate(self):
        if self.events is None:
            raise RuntimeError("Events must be resolved before validation.")

        _catch_duplicates(self.events, lambda event: event.name, "event")

        if not self.remote:
            self.events = [event for event in self.events if not event.remote]

        stop_event = next(
            (event for event in self.events if event.name == STOP_EVENT),
            None,
        )
        if stop_event is None:
            raise ValueError("A 'stop' event must be defined in the simulation.")

        enact_event = next(
            (event for event in self.events if event.name == DRIVING_EVENT),
            None,
        )
        if enact_event is None:
            raise ValueError("An 'enact' event must be defined in the simulation.")

        if self.step_every_ms is not None:
            enact_event.triggers.append(PeriodicTrigger(self.step_every_ms))
        if self.max_steps is not None:
            enact_event.trigger_bucket.max_triggers = self.max_steps
            stop_event.triggers.append(
                PeriodicCascadeTrigger(DRIVING_EVENT, self.max_steps)
            )
        if self.timeout is not None:
            stop_event.triggers.append(
                ScheduledTrigger(timedelta(seconds=self.timeout))
            )
        enact_event.trigger_bucket.condition = "all"
        stop_event.trigger_bucket.condition = "all"

        if enact_event.triggers == []:
            self.logger.warning("Manual simulation required!")
            self.logger.warning(
                "Use 'step()' to advance the simulation, and 'stop()' to interrupt it."
            )

    @property
    def callbacks(self) -> list[EclypseEvent]:
        """Configured post-event callbacks and metrics."""
        if self.events is None:
            return []
        return [
            callback for callback in self.events if callback.role is not EventRole.EVENT
        ]

    @property
    def logger(self) -> Logger:
        """Logger bound to the config component."""
        return logger.bind(id="SimulationConfig")

    def runtime_env(self) -> dict[str, str]:
        """Return the runtime environment variables for this configuration."""
        return build_runtime_env(
            seed=cast("int", self.seed),
            log_level=self.log_level,
            path=cast("Path", self.path),
            log_to_file=self.log_to_file,
        )

    def prepare_runtime(self):
        """Apply runtime environment settings once for the current process."""
        if self._runtime_prepared:
            return
        apply_runtime_env(self.runtime_env())
        self._runtime_prepared = True

    def to_dict(self) -> dict[str, Any]:
        """Serialize the configuration into a JSON-friendly mapping."""
        if self.events is None or self.reporters is None:
            raise RuntimeError(
                "SimulationConfig must be fully initialized before serialization."
            )

        return {
            "step_every_ms": self.step_every_ms,
            "timeout": self.timeout,
            "max_steps": self.max_steps,
            "events": [event.name for event in self.events],
            "reporters": list(self.reporters.keys()),
            "include_default_metrics": self.include_default_metrics,
            "seed": self.seed,
            "path": str(self.path),
            "log_to_file": self.log_to_file,
            "log_level": self.log_level,
            "report_chunk_size": self.report_chunk_size,
            "report_format": self.report_format,
            "report_backend": (
                self.report_backend.name
                if self.report_backend is not None
                and not isinstance(self.report_backend, str)
                else self.report_backend
            ),
            "remote": bool(self.remote),
            "default_strategy": (
                self.default_strategy.__class__.__name__
                if self.default_strategy is not None
                else None
            ),
        }


def _require_module(module_name: str, *, install_target: str | None = None):
    """Require a module and raise an ImportError if it is not found."""
    try:
        __import__(module_name)
    except ImportError as e:
        if e.name and e.name != module_name:
            raise
        raise ImportError(
            f"{module_name} is not installed. Please install it with "
            f"'pip install {install_target or module_name}'."
        ) from e


def _catch_duplicates(items: list[Any], access_fn: Callable[[Any], Any], label: str):
    counts: dict[Any, int] = defaultdict(lambda: 0)
    for item in items:
        key = access_fn(item)
        counts[key] += 1
        if counts[key] > 1:
            raise ValueError(f"Duplicated {label} found: {key}")
