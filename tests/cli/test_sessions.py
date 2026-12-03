"""Checks for session failure handling."""

from concurrent.futures import Future
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from eclypse.cli import sessions


def test_stale_and_starting_sessions(tmp_path, monkeypatch):
    class Disconnected:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def settimeout(self, _seconds):
            pass

        def connect(self, _path):
            raise ConnectionRefusedError

    with pytest.raises(ValueError, match="Invalid session ID"):
        sessions.request(tmp_path, "../forbidden", "status")
    session_id = "a1" * 6
    with pytest.raises(ValueError, match="not found"):
        sessions.request(tmp_path, session_id, "status")
    path = sessions._directory(tmp_path, session_id)
    path.mkdir(parents=True)
    assert sessions.request(tmp_path, session_id, "status")["status"] == "starting"
    sessions._save(path, {"status": "running", "socket": "/tmp/absent"})
    monkeypatch.setattr(sessions.socket, "socket", lambda *_: Disconnected())
    assert sessions.request(tmp_path, session_id, "status")["status"] == "interrupted"
    with pytest.raises(RuntimeError, match="unavailable"):
        sessions.request(tmp_path, session_id, "trigger", "x")
    sessions._save(path, {"status": "failed", "message": "worker failed"})
    with pytest.raises(RuntimeError, match="worker failed"):
        sessions.request(tmp_path, session_id, "trigger", "x")


def test_start_returns_id_without_polling(tmp_path, monkeypatch):
    def popen(argv, **kwargs):
        assert kwargs["pass_fds"]
        assert (
            sessions._state(sessions._directory(tmp_path, argv[-1]))["status"]
            == "starting"
        )

    monkeypatch.setattr(sessions.subprocess, "Popen", popen)
    state = sessions.start(tmp_path, {})
    assert state["status"] == "starting"
    # The fake worker did not inherit the lock, which simulates an immediate crash.
    assert (
        sessions.request(tmp_path, state["session_id"], "status")["status"] == "failed"
    )


def test_launch_failure_is_recorded(tmp_path, monkeypatch):
    def fail(*_args, **_kwargs):
        raise OSError("cannot spawn")

    monkeypatch.setattr(sessions.subprocess, "Popen", fail)
    with pytest.raises(RuntimeError, match="cannot spawn"):
        sessions.start(tmp_path, {})
    assert sessions.list_sessions(tmp_path)[0]["status"] == "failed"


def test_worker_records_invalid_options(tmp_path):
    session_id = "aa" * 6
    folder = sessions._directory(tmp_path, session_id)
    folder.mkdir(parents=True)
    with pytest.raises(FileNotFoundError):
        sessions.serve(tmp_path, session_id)
    assert sessions._state(folder)["status"] == "failed"


def test_worker_never_reuses_an_existing_run_directory(tmp_path, monkeypatch):
    session_id = "aa" * 6
    folder = sessions._directory(tmp_path, session_id)
    folder.mkdir(parents=True)
    (folder / "options.json").write_text("{}")
    monkeypatch.setattr(
        sessions,
        "Experiment",
        lambda *_: SimpleNamespace(
            prepare=lambda **_: (None, [], SimpleNamespace(path=tmp_path))
        ),
    )
    with pytest.raises(FileExistsError):
        sessions.serve(tmp_path, session_id)
    assert sessions._state(folder)["status"] == "failed"


def test_worker_stops_simulation_if_socket_breaks(tmp_path, monkeypatch):
    from eclypse import simulation  # noqa: PLC0415

    session_id = "0f" * 6
    folder = sessions._directory(tmp_path, session_id)
    folder.mkdir(parents=True)
    (folder / "options.json").write_text('{"node_assets":[],"edge_assets":[]}')
    config = SimpleNamespace(events=[], path=tmp_path / "run")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(
        sessions,
        "Experiment",
        lambda *_: SimpleNamespace(prepare=lambda **_: (object(), [], config)),
    )
    stopped = []
    monkeypatch.setattr(
        simulation,
        "Simulation",
        lambda *_: SimpleNamespace(
            path=tmp_path,
            steps_completed=0,
            status=SimpleNamespace(name="RUNNING"),
            start=lambda: None,
            stop=lambda: stopped.append(True),
        ),
    )

    class DroppedConnection:
        def readline(self, _size):
            return b'["status", null]'

        def write(self, _data):
            raise BrokenPipeError

    class Client(nullcontext):
        def __init__(self, stream):
            super().__init__()
            self.stream = stream

        def settimeout(self, _seconds):
            pass

        def makefile(self, _mode):
            return nullcontext(self.stream)

    def reset(_size):
        raise ConnectionResetError

    connections = iter(
        [
            Client(SimpleNamespace(readline=reset)),
            Client(SimpleNamespace(readline=lambda _: b"")),
            Client(DroppedConnection()),
        ]
    )

    def accept():
        try:
            return next(connections), None
        except StopIteration:
            raise OSError("socket broke") from None

    server = SimpleNamespace(bind=lambda _: None, listen=lambda: None, accept=accept)
    monkeypatch.setattr(sessions.socket, "socket", lambda *_: nullcontext(server))
    monkeypatch.setattr(sessions, "select", lambda *_: None)
    monkeypatch.setattr(sessions, "_completion_notice", lambda *_: nullcontext(None))
    with pytest.raises(OSError, match="socket broke"):
        sessions.serve(tmp_path, session_id)
    assert stopped == [True]
    assert sessions._state(folder)["status"] == "failed"


@pytest.mark.parametrize("message", [None, "callback failed"])
def test_command_arriving_after_worker_finishes(tmp_path, message):
    completed = Future()
    if message:
        completed.set_exception(RuntimeError(message))
    else:
        completed.set_result(None)
    reply = sessions._reply(
        SimpleNamespace(steps_completed=2),
        completed,
        tmp_path,
        {"status": "running"},
        set(),
        "step",
        1,
    )
    stopped = sessions._state(tmp_path)
    assert stopped["status"] == ("failed" if message else "stopped")
    assert stopped["steps_completed"] == 2
    assert reply == (
        {"error": message, "failed": True}
        if message
        else {"error": "Session is stopped"}
    )


def test_client_observes_terminal_state_when_socket_closes(tmp_path):
    state = {"status": "failed", "message": "callback failed"}
    sessions._save(tmp_path, state)

    class Stream:
        response = b""

        def write(self, _message):
            pass

        def flush(self):
            pass

        def readline(self):
            return self.response

    stream = Stream()
    client = SimpleNamespace(makefile=lambda _: nullcontext(stream))
    assert sessions._exchange(client, tmp_path, "session", "status", None) == state
    with pytest.raises(RuntimeError, match="callback failed"):
        sessions._exchange(client, tmp_path, "session", "step", 1)
    stream.response = b'{"error":"callback failed","failed":true}\n'
    with pytest.raises(RuntimeError, match="callback failed"):
        sessions._exchange(client, tmp_path, "session", "step", 1)


def test_wait_preserves_progress_if_runtime_stops(tmp_path):
    state = {
        "status": "running",
        "simulation_status": "idle",
        "steps_requested": 3,
        "steps_completed": 1,
    }
    assert sessions.wait_for_steps(tmp_path, "session", state, None) == {
        **state,
        "request": "incomplete",
        "reason": "idle",
    }


def test_wait_has_no_default_deadline(tmp_path, monkeypatch):
    state = {"status": "running", "steps_requested": 3, "steps_completed": 1}
    monkeypatch.setattr(sessions, "sleep", lambda _seconds: None)
    monkeypatch.setattr(
        sessions,
        "request",
        lambda *_args, **_kwargs: {
            **state,
            "steps_completed": 3,
        },
    )
    assert (
        sessions.wait_for_steps(tmp_path, "session", state, None)["request"]
        == "completed"
    )


@pytest.mark.parametrize("times", [(0, 1), (0, 0, 1), (0, 0, 0)])
def test_wait_timeout_returns_last_progress(tmp_path, monkeypatch, times):
    state = {"status": "running", "steps_requested": 3, "steps_completed": 1}
    times = iter(times)
    monkeypatch.setattr(sessions, "monotonic", lambda: next(times))
    monkeypatch.setattr(sessions, "sleep", lambda _seconds: None)

    def timed_out(*_args, **_kwargs):
        raise TimeoutError

    monkeypatch.setattr(sessions, "request", timed_out)
    assert sessions.wait_for_steps(tmp_path, "session", state, 0.1) == {
        **state,
        "request": "incomplete",
        "reason": "timeout",
    }


def test_status_preserves_orderly_stop_when_worker_exits(tmp_path, monkeypatch):
    (tmp_path / "worker.lock").touch()
    states = iter(({"status": "running"}, {"status": "stopped"}))
    monkeypatch.setattr(sessions, "_state", lambda _: next(states))
    assert sessions._available_state(tmp_path)["status"] == "stopped"


def test_resolve_only_active_session(tmp_path):
    def session(session_id, status):
        folder = sessions._directory(tmp_path, session_id)
        folder.mkdir(parents=True)
        sessions._save(folder, {"status": status})

    first, second, third = ("a" * 12, "b" * 12, "c" * 12)
    session(first, "stopped")
    session(second, "starting")
    assert sessions.resolve_id(tmp_path, None) == second
    session(third, "running")
    with pytest.raises(ValueError, match=f"{second}, {third}"):
        sessions.resolve_id(tmp_path, None)
    assert sessions.resolve_id(tmp_path, third) == third
