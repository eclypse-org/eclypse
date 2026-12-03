from __future__ import annotations

from pathlib import Path

import pytest

from eclypse.placement.strategies import (
    BestFitStrategy,
    StaticStrategy,
)
from eclypse.simulation._simulator.local import SimulationState
from eclypse.simulation.config import SimulationConfig
from eclypse.simulation.simulation import Simulation

from ._helpers import wait_until


@pytest.mark.integration
def test_manual_simulation_runtime_uses_global_strategy_when_application_has_none(
    tmp_path: Path,
    sample_infrastructure,
    sample_application,
):
    config = SimulationConfig(
        path=tmp_path / "global-strategy-simulation",
        report_backend="pandas",
        report_format="csv",
        step_every_ms=None,
        default_strategy=StaticStrategy({"gateway": "edge-a", "worker": "edge-b"}),
    )
    simulation = Simulation(sample_infrastructure, config)
    simulation.register(sample_application)

    simulation.start()
    simulation.step()
    wait_until(lambda: simulation.steps_completed == 1)

    placement = simulation.simulator.placements[sample_application.id]
    wait_until(lambda: placement.mapping == {"gateway": "edge-a", "worker": "edge-b"})

    simulation.stop()
    assert simulation.status is SimulationState.IDLE


@pytest.mark.integration
def test_manual_simulation_runtime_handles_partial_placement(
    tmp_path: Path,
    sample_infrastructure,
    sample_application,
):
    sample_application.nodes["worker"]["cpu"] = 100

    config = SimulationConfig(
        path=tmp_path / "partial-placement-simulation",
        report_backend="pandas",
        report_format="csv",
        step_every_ms=None,
    )
    simulation = Simulation(sample_infrastructure, config)
    simulation.register(sample_application, BestFitStrategy())

    simulation.start()
    simulation.step()
    wait_until(lambda: simulation.steps_completed == 1)

    placement = simulation.simulator.placements[sample_application.id]
    wait_until(lambda: placement.mapping == {})

    simulation.stop()
    assert simulation.status is SimulationState.IDLE


@pytest.mark.integration
def test_manual_simulation_runtime_handles_no_placement(
    tmp_path: Path,
    sample_infrastructure,
    sample_application,
):
    sample_application.nodes["gateway"]["cpu"] = 100
    sample_application.nodes["worker"]["cpu"] = 100

    config = SimulationConfig(
        path=tmp_path / "no-placement-simulation",
        report_backend="pandas",
        report_format="csv",
        step_every_ms=None,
    )
    simulation = Simulation(sample_infrastructure, config)
    simulation.register(sample_application, BestFitStrategy())

    simulation.start()
    simulation.step()
    wait_until(lambda: simulation.steps_completed == 1)

    placement = simulation.simulator.placements[sample_application.id]
    wait_until(lambda: placement.mapping == {})

    simulation.stop()
    assert simulation.status is SimulationState.IDLE
