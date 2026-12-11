from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
import pytest

from eclypse.report.metrics import metric
from eclypse.report.report import Report
from eclypse.simulation._simulator.local import SimulationState
from eclypse.simulation.config import SimulationConfig
from eclypse.simulation.simulation import Simulation
from eclypse.workflow.event import (
    EventRole,
    once_at,
)


@pytest.mark.integration
def test_manual_simulation_runtime_generates_reports_and_config(
    tmp_path: Path,
    sample_infrastructure,
    sample_application,
    static_strategy,
):
    config = SimulationConfig(
        path=tmp_path / "manual-simulation",
        report_backend="pandas",
        report_format="csv",
        include_default_metrics=True,
        step_every_ms=None,
        max_steps=2,
    )
    simulation = Simulation(sample_infrastructure, config)
    simulation.register(sample_application, static_strategy)

    simulation.start()
    simulation.step()
    simulation.step()
    simulation.stop()

    report = simulation.report
    service_rows = report.service()
    simulation_rows = report.simulation()

    assert simulation.status is SimulationState.IDLE
    assert (simulation.path / "config.json").exists()
    assert (simulation.path / "csv" / "service.csv").exists()
    assert (simulation.path / "csv" / "simulation.csv").exists()
    assert "placement" in service_rows["callback_id"].tolist()
    assert "required_cpu" in service_rows["callback_id"].tolist()
    assert "step_number" in simulation_rows["callback_id"].tolist()
    assert report.application().iloc[0]["application_id"] == sample_application.id


@pytest.mark.integration
def test_local_service_metric_runs_once_per_service_and_step(
    tmp_path, sample_infrastructure, sample_application, static_strategy
):
    calls = []

    @metric.service(name="value", report="json")
    def value(service_id, *_args, **_kwargs):
        calls.append(service_id)
        return 1.0

    simulation = Simulation(
        sample_infrastructure,
        SimulationConfig(path=tmp_path / "run", events=[value], max_steps=5),
    )
    simulation.register(sample_application, static_strategy)
    simulation.start()
    simulation.wait(timeout=5)
    simulation.simulator.thread.join(timeout=2)

    assert simulation.status is SimulationState.IDLE
    rows = (simulation.path / "json" / "service.jsonl").read_text().splitlines()
    assert len(rows) == 5
    assert calls == ["gateway", "worker"] * 5
    assert all(
        json.loads(row)["data"] == [["shop", "gateway", 1.0], ["shop", "worker", 1.0]]
        for row in rows
    )


@pytest.mark.integration
@pytest.mark.parametrize("chunk_size", [1, 100])
@pytest.mark.parametrize("invalid", [False, True])
def test_json_metric_shutdown_after_write_or_final_flush(
    tmp_path,
    sample_infrastructure,
    sample_application,
    static_strategy,
    chunk_size,
    invalid,
):
    @metric.service(name="value", report="json")
    def value(*_args, **_kwargs):
        return object() if invalid else np.float32(0.5)

    simulation = Simulation(
        sample_infrastructure,
        SimulationConfig(
            path=tmp_path / "run",
            events=[value],
            max_steps=5,
            report_chunk_size=chunk_size,
        ),
    )
    simulation.register(sample_application, static_strategy)
    simulation.start()
    try:
        if invalid:
            with pytest.raises(RuntimeError, match="Simulation report is incomplete"):
                simulation.wait(timeout=5)
            assert not simulation._finished_logged
        else:
            simulation.wait(timeout=5)
            rows = (simulation.path / "json" / "service.jsonl").read_text().splitlines()
            assert len(rows) == 5
            assert all(
                all(value == 0.5 for _, _, value in json.loads(row)["data"])
                for row in rows
            )
        assert simulation.status is SimulationState.IDLE
        assert simulation.simulator._finished.is_set()
    finally:
        simulation.simulator.thread.join(timeout=2)


@pytest.mark.integration
def test_auto_simulation_runtime_writes_summary_outputs(
    tmp_path: Path,
    sample_infrastructure,
    sample_application,
    static_strategy,
):
    config = SimulationConfig(
        path=tmp_path / "auto-simulation",
        report_backend="pandas",
        report_format="csv",
        include_default_metrics=True,
        step_every_ms="auto",
        max_steps=2,
    )
    simulation = Simulation(sample_infrastructure, config)
    simulation.register(sample_application, static_strategy)

    simulation.start()
    simulation.wait(timeout=10)

    report = Report(simulation.path, backend="pandas", report_format="csv")
    simulation_rows = report.simulation()

    assert simulation.status is SimulationState.IDLE
    assert "seed" in simulation_rows["callback_id"].tolist()
    assert "simulation_time" in simulation_rows["callback_id"].tolist()
    assert report.infrastructure().iloc[0]["callback_id"] == "alive_nodes"


@pytest.mark.integration
def test_wrapped_event_runtime_reports_custom_metric(
    tmp_path: Path,
    sample_infrastructure,
    sample_application,
    static_strategy,
):
    @once_at(
        step=0,
        event_type="simulation",
        activates_on=["start", ("start", 1.0), ("start", [1])],
        role=EventRole.METRIC,
        report="csv",
        verbose=True,
    )
    def wrapped_runtime_metric(*_args):
        return {"wrapped_value": 7}

    config = SimulationConfig(
        path=tmp_path / "wrapped-event-simulation",
        report_backend="pandas",
        report_format="csv",
        events=[wrapped_runtime_metric],
        step_every_ms="auto",
        max_steps=1,
    )
    simulation = Simulation(sample_infrastructure, config)
    simulation.register(sample_application, static_strategy)

    simulation.start()
    simulation.wait(timeout=10)

    simulation_csv = simulation.path / "csv" / "simulation.csv"
    with simulation_csv.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    assert simulation.status is SimulationState.IDLE
    assert simulation_csv.exists()
    assert any(row["event_id"] == "start" for row in rows)
    assert any(row["callback_id"] == "wrapped_runtime_metric" for row in rows)


@pytest.mark.integration
def test_auto_simulation_runtime_stops_after_event_failure(
    tmp_path: Path,
    sample_infrastructure,
    sample_application,
    static_strategy,
):
    calls = []

    @once_at(
        step=0,
        event_type="simulation",
        activates_on=["start"],
        verbose=True,
    )
    def failing_runtime_event(*_args):
        calls.append("failed")
        raise RuntimeError("boom")

    config = SimulationConfig(
        path=tmp_path / "failing-event-simulation",
        report_backend="pandas",
        report_format="csv",
        events=[failing_runtime_event],
        step_every_ms="auto",
        max_steps=5,
    )
    simulation = Simulation(sample_infrastructure, config)
    simulation.register(sample_application, static_strategy)

    simulation.start()
    simulation.wait(timeout=10)

    assert simulation.status is SimulationState.IDLE
    assert calls == ["failed"]
    assert simulation.steps_completed < 5
