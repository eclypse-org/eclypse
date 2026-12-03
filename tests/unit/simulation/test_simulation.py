from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from eclypse.simulation.simulation import (
    Simulation,
    _local_remote_event_call,
)


def test_local_remote_event_call_uses_matching_dispatch():
    calls: list[tuple[str, tuple, dict]] = []
    local = SimpleNamespace(
        start=lambda *args, **kwargs: calls.append(("local", args, kwargs))
    )
    remote = SimpleNamespace(
        start=SimpleNamespace(
            remote=lambda *args, **kwargs: calls.append(("remote", args, kwargs))
        )
    )

    _local_remote_event_call(local, None, "start", 1, value=2)
    _local_remote_event_call(remote, object(), "start", 3, value=4)

    assert calls == [
        ("local", (1,), {"value": 2}),
        ("remote", (3,), {"value": 4}),
    ]


def test_simulation_register_start_step_stop_and_report(
    monkeypatch,
    sample_infrastructure,
    sample_application,
    simulation_config,
    static_strategy,
    dummy_logger,
):
    event_calls: list[tuple[str, tuple, dict]] = []

    monkeypatch.setattr(
        "eclypse.simulation.simulation._local_remote_event_call",
        lambda sim, remote, fn, *args, **kwargs: event_calls.append((fn, args, kwargs)),
    )
    report_calls: list[tuple] = []
    monkeypatch.setattr(
        "eclypse.simulation.simulation.Report",
        lambda *args: report_calls.append(args) or "report-object",
    )

    simulation = Simulation(sample_infrastructure, simulation_config)
    monkeypatch.setattr(simulation, "_logger", dummy_logger)
    simulation.register(sample_application, static_strategy)
    simulation.start()
    simulation.step()
    simulation.step(count=100)
    with pytest.raises(ValueError, match="positive"):
        simulation.step(count=0)
    simulation.stop(blocking=False)

    assert sample_application.id in simulation.applications
    assert event_calls[0][0] == "start"
    assert event_calls[1][0] == "trigger"
    assert event_calls[2] == ("trigger", event_calls[1][1], {"count": 100})
    eclypse_messages = [
        args[0] for level, args in dummy_logger.records if level == "ECLYPSE"
    ]
    assert any("Simulation configuration | " in msg for msg in eclypse_messages)
    assert any("infrastructure=edge-cloud" in msg for msg in eclypse_messages)
    assert "Simulation started." in eclypse_messages
    assert simulation.report == "report-object"
    assert report_calls
    assert simulation.path == simulation_config.path


def test_simulation_wait_handles_single_keyboard_interrupt(
    monkeypatch,
    sample_infrastructure,
    simulation_config,
):
    simulation = Simulation(sample_infrastructure, simulation_config)
    stop_calls: list[bool] = []

    class InterruptibleSimulator:
        def __init__(self):
            self.calls = 0

        def wait(self, timeout=None):
            del timeout
            self.calls += 1
            if self.calls == 1:
                raise KeyboardInterrupt
            return None

    monkeypatch.setattr(simulation, "simulator", InterruptibleSimulator())
    monkeypatch.setattr(
        simulation, "stop", lambda blocking=False: stop_calls.append(blocking)
    )

    simulation.wait()

    assert stop_calls == [False]


def test_simulation_wait_reraises_second_keyboard_interrupt(
    monkeypatch,
    sample_infrastructure,
    simulation_config,
):
    simulation = Simulation(sample_infrastructure, simulation_config)
    stop_calls: list[bool] = []

    class AlwaysInterruptedSimulator:
        def wait(self, timeout=None):
            del timeout
            raise KeyboardInterrupt

    monkeypatch.setattr(simulation, "simulator", AlwaysInterruptedSimulator())
    monkeypatch.setattr(
        simulation, "stop", lambda blocking=False: stop_calls.append(blocking)
    )

    with pytest.raises(KeyboardInterrupt):
        simulation.wait()

    assert stop_calls == [False]


def test_simulation_start_without_path_and_blocking_stop(
    monkeypatch,
    sample_infrastructure,
    simulation_config,
):
    simulation = Simulation(sample_infrastructure, simulation_config)
    calls: list[object] = []
    simulation._sim_config.path = None

    monkeypatch.setattr(
        "eclypse.simulation.simulation._local_remote_event_call",
        lambda sim, remote, fn, *args, **kwargs: calls.append((fn, args, kwargs)),
    )
    monkeypatch.setattr(
        simulation, "wait", lambda timeout=None: calls.append(("wait", timeout))
    )

    simulation.start()
    simulation.stop()

    assert simulation.status is simulation.simulator.status
    assert calls == [
        ("start", (), {}),
        ("stop", (), {}),
        ("wait", None),
    ]


def test_remote_startup_confirmation_is_opt_in(
    monkeypatch, sample_infrastructure, simulation_config
):
    simulation = Simulation(sample_infrastructure, simulation_config)
    simulation.remote = object()
    confirmation = object()
    calls = []
    monkeypatch.setattr(
        "eclypse.simulation.simulation._local_remote_event_call",
        lambda *_args: confirmation,
    )
    monkeypatch.setattr("eclypse.simulation.simulation.ray_backend.get", calls.append)

    simulation.start()
    assert calls == []
    simulation_config.strict_runtime = True
    simulation.start()
    assert calls == [confirmation]


def test_simulation_run_helpers_and_context_cleanup(
    monkeypatch,
    sample_infrastructure,
    simulation_config,
):
    simulation = Simulation(sample_infrastructure, simulation_config)
    calls: list[object] = []

    monkeypatch.setattr(simulation, "start", lambda: calls.append("start"))
    monkeypatch.setattr(simulation, "step", lambda: calls.append("step"))
    monkeypatch.setattr(simulation, "stop", lambda: calls.append("stop"))
    monkeypatch.setattr(
        simulation,
        "wait",
        lambda timeout=None: calls.append(("wait", timeout)),
    )
    monkeypatch.setattr(
        type(simulation),
        "status",
        property(lambda _self: SimpleNamespace(name="RUNNING")),
    )

    simulation.run(steps=2)
    assert calls == ["start", "step", "step", "stop"]

    calls.clear()
    simulation.run(seconds=0.5)
    assert calls == ["start", ("wait", 0.5), "stop"]

    calls.clear()
    simulation.run()
    assert calls == ["start", ("wait", None)]

    with pytest.raises(ValueError, match="Only one"):
        simulation.run(steps=1, seconds=1)
    with pytest.raises(ValueError, match="steps"):
        simulation.run(steps=-1)
    with pytest.raises(ValueError, match="seconds"):
        simulation.run(seconds=-1)

    calls.clear()
    with simulation as managed:
        assert managed is simulation
    assert calls == ["stop"]

    def fail_stop():
        calls.append("failed-stop")
        raise RuntimeError("boom")

    monkeypatch.setattr(simulation, "stop", fail_stop)
    with pytest.raises(RuntimeError, match="boom"), simulation:
        pass
    assert calls[-1] == "failed-stop"


def test_simulation_remote_paths_and_report_cache(
    monkeypatch,
    sample_infrastructure,
    sample_application,
    simulation_config,
    static_strategy,
):
    ray_calls: list[object] = []
    report_calls: list[tuple[object, object, object]] = []

    class RemoteActor:
        def __init__(self):
            self.register = SimpleNamespace(
                remote=lambda app, strategy: ("register", app.id, strategy)
            )
            self.wait = SimpleNamespace(remote=lambda timeout=None: ("wait", timeout))
            self.get_status = SimpleNamespace(remote=lambda: "REMOTE-STATUS")
            self.get_steps_completed = SimpleNamespace(remote=lambda: 2)

    remote_actor = RemoteActor()
    remote = SimpleNamespace(
        env_vars=None,
        build=lambda **_kwargs: remote_actor,
    )
    simulation_config.remote = remote
    monkeypatch.setattr(
        "eclypse.simulation.simulation.ray_backend.get",
        lambda value: ray_calls.append(value) or value,
    )
    monkeypatch.setattr(
        "eclypse.simulation.simulation.Report",
        lambda path, backend, fmt: (
            report_calls.append((path, backend, fmt)) or "report"
        ),
    )

    simulation = Simulation(sample_infrastructure, simulation_config)
    simulation.register(sample_application, static_strategy)
    simulation.wait(timeout=2.0)

    assert simulation.status == "REMOTE-STATUS"
    assert simulation.steps_completed == 2
    assert simulation.report == "report"
    assert simulation.report == "report"
    assert remote.env_vars == simulation_config.runtime_env()
    assert ("register", sample_application.id, static_strategy) in ray_calls
    assert ("wait", 2.0) in ray_calls
    assert ("wait", None) in ray_calls
    assert report_calls == [
        (
            simulation.path,
            simulation_config.report_backend,
            simulation_config.report_format,
        )
    ]

    with pytest.raises(ValueError, match="All services must have a logic"):
        simulation.register(
            SimpleNamespace(id="plain-app", has_service_implementations=False),
            static_strategy,
        )


def test_simulation_register_uses_default_strategy_and_requires_one(
    monkeypatch,
    sample_infrastructure,
    sample_application,
    simulation_config,
    static_strategy,
    dummy_logger,
):
    simulation = Simulation(sample_infrastructure, simulation_config)

    with pytest.raises(ValueError, match="Must provide a default placement strategy"):
        simulation.register(sample_application)

    simulation_config.default_strategy = static_strategy
    simulation = Simulation(sample_infrastructure, simulation_config)
    monkeypatch.setattr(simulation, "_logger", dummy_logger)
    simulation.register(sample_application)

    assert sample_application.id in simulation.applications
    assert not any(level == "warning" for level, _ in dummy_logger.records)


def test_simulation_monitored_reads_only_the_pushed_values(
    sample_infrastructure,
    simulation_config,
):
    simulation = Simulation(sample_infrastructure, simulation_config)
    assert simulation.monitored == []

    def row(name, timestamp, n_event, value):
        return {
            "timestamp": timestamp,
            "event_name": name,
            "event_idx": n_event,
            "callback_name": name,
            "data": ["shop", "worker", value],
        }

    path = simulation.path / "json" / "service.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(
        "\n".join(
            json.dumps(item)
            for item in (
                row("service_monitor", "2026-01-01T00:00:01", 2, {"load": 5}),
                row("step_result", "2026-01-01T00:00:00", 1, 7),
                row(
                    "service_monitor",
                    "2026-01-01T00:00:00",
                    1,
                    {"load": 3, "n_event": 99, "node_id": "edge-a"},
                ),
            )
        )
    )

    identity = {"application_id": "shop", "service_id": "worker"}
    assert simulation.monitored == [
        {
            **identity,
            "load": 3,
            "node_id": "edge-a",
            "timestamp": "2026-01-01T00:00:00",
            "n_event": 1,
        },
        {**identity, "load": 5, "timestamp": "2026-01-01T00:00:01", "n_event": 2},
    ]
