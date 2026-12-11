"""Own a manual simulation in a detached local process."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
from concurrent.futures import Future
from contextlib import (
    contextmanager,
    suppress,
)
from pathlib import Path
from select import select
from tempfile import TemporaryDirectory
from threading import Thread
from time import (
    monotonic,
    sleep,
)
from typing import cast
from uuid import uuid4

from eclypse.cli.execution import (
    Experiment,
    run_metadata,
)
from eclypse.cli.results import (
    manifest,
    write_manifest,
)

_ACTIVE = {"starting", "running", "stopping"}


def _directory(project: Path, session_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12}", session_id):
        raise ValueError(f"Invalid session ID: {session_id}")
    return project / ".eclypse" / "sessions" / session_id


def _state(folder: Path) -> dict:
    return json.loads((folder / "state.json").read_text(encoding="utf-8"))


def _save(folder: Path, state: dict) -> None:
    temporary = folder / "state.tmp"
    temporary.write_text(json.dumps(state), encoding="utf-8")
    temporary.replace(folder / "state.json")


def start(project: Path, options: dict) -> dict:
    """Launch the worker and return its ID without waiting for readiness."""
    import fcntl

    session_id = uuid4().hex[:12]
    folder = _directory(project, session_id)
    folder.mkdir(parents=True, mode=0o700)
    (folder / "options.json").write_text(
        json.dumps(options, default=str), encoding="utf-8"
    )
    log = folder / "worker.log"
    state = {
        "session_id": session_id,
        "status": "starting",
        "log": str(log),
        "steps_requested": 0,
        "steps_completed": 0,
    }
    with (folder / "worker.lock").open("xb") as lease, log.open("w") as output:
        # Inherit the lock so even a worker crash before Python starts is detectable.
        fcntl.flock(lease, fcntl.LOCK_EX)
        _save(folder, state)
        try:
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "eclypse.cli.sessions",
                    str(project),
                    session_id,
                ],
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=output,
                cwd=project,
                start_new_session=True,
                pass_fds=(lease.fileno(),),
            )
        except OSError as exc:
            _save(folder, {**state, "status": "failed", "message": str(exc)})
            raise RuntimeError(f"Could not launch session {session_id}: {exc}") from exc
    return state


def _available_state(folder: Path) -> dict:
    state = _state(folder)
    lease = folder / "worker.lock"
    if state["status"] not in _ACTIVE or not lease.exists():
        return state
    import fcntl

    with lease.open("rb") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return state
        state = _state(folder)
        if state["status"] in _ACTIVE:
            status = "failed" if state["status"] == "starting" else "interrupted"
            return {
                **state,
                "status": status,
                "message": "Worker exited; see the session log.",
            }
        return state


def _session_folders(project: Path):
    root = project / ".eclypse" / "sessions"
    return (path for path in sorted(root.glob("[0-9a-f]" * 12)) if path.is_dir())


def resolve_id(project: Path, session_id: str | None) -> str:
    """Select a named session or the sole active session in this project."""
    if session_id is not None:
        return session_id
    active = [
        folder.name
        for folder in _session_folders(project)
        if (folder / "state.json").is_file()
        and _available_state(folder)["status"] in _ACTIVE
    ]
    if not active:
        raise ValueError(
            "No active session in this project. Run 'eclypse session list'."
        )
    if len(active) != 1:
        raise ValueError(
            f"Multiple active sessions: {', '.join(active)}. Supply a session ID."
        )
    return active[0]


def request(
    project: Path, session_id: str | None, action: str, value=None, *, timeout=30
) -> dict:
    """Send one command, without retrying a command of uncertain outcome."""
    project = project.resolve()
    session_id = resolve_id(project, session_id)
    folder = _directory(project, session_id)
    if not folder.is_dir():
        raise ValueError(f"Session '{session_id}' not found")
    if not (folder / "state.json").exists() and action == "status":
        return {"session_id": session_id, "status": "starting"}
    state = _available_state(folder)
    if state["status"] != "running":
        if action == "status":
            return state
        status = state["status"]
        if status == "failed":
            message = state.get("message", "see the session log")
            raise RuntimeError(f"Session {session_id} failed: {message}")
        hint = (
            " Check 'eclypse session status' and retry when ready."
            if status == "starting"
            else ""
        )
        raise ValueError(f"Session {session_id} is {status}.{hint}")
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(timeout)
        try:
            client.connect(state["socket"])
        except (ConnectionRefusedError, FileNotFoundError):
            state = _state(folder)
            if action == "status":
                return (
                    {**state, "status": "interrupted"}
                    if state["status"] == "running"
                    else state
                )
            raise RuntimeError(f"Session {session_id} is unavailable") from None
        return _exchange(client, folder, session_id, action, value)


def _exchange(client: socket.socket, folder: Path, session_id: str, action: str, value):
    response = b""
    with (
        suppress(BrokenPipeError, ConnectionResetError),
        client.makefile("rwb") as stream,
    ):
        stream.write((json.dumps([action, value]) + "\n").encode())
        stream.flush()
        response = stream.readline()
    if not response:
        state = _available_state(folder)
        if action == "status" and state["status"] != "running":
            return state
        message = state.get(
            "message", "Session closed the connection; see the session log."
        )
        raise RuntimeError(f"Session {session_id}: {message}")
    reply = json.loads(response)
    if "error" in reply:
        if reply.get("failed"):
            raise RuntimeError(f"Session {session_id}: {reply['error']}")
        raise ValueError(reply["error"])
    return reply


def list_sessions(project: Path) -> list[dict]:
    """Return known local sessions."""
    return [
        request(project, folder.name, "status") for folder in _session_folders(project)
    ]


def serve(project: Path, session_id: str) -> None:
    """Run the single-owner request loop."""
    folder = _directory(project, session_id)
    state = (
        _state(folder)
        if (folder / "state.json").exists()
        else {
            "session_id": session_id,
            "status": "starting",
            "steps_requested": 0,
            "steps_completed": 0,
        }
    )
    simulation = None
    completed: Future[None] = Future()
    try:
        from eclypse.simulation import Simulation
        from eclypse.utils.constants import (
            DRIVING_EVENT,
            START_EVENT,
            STOP_EVENT,
        )

        options = json.loads((folder / "options.json").read_text(encoding="utf-8"))
        sys.path.insert(0, str(project))
        experiment = Experiment(project, options)
        infra, apps, config = experiment.prepare(manual=True)
        run_dir = cast("Path", config.path)
        run_dir.mkdir(parents=True, exist_ok=False)
        state["run_dir"] = str(run_dir)
        metadata = run_metadata(experiment, infra, [app for app, _ in apps], config)
        metadata.update(
            session_id=session_id, config=config.to_dict(), status="starting"
        )
        write_manifest(run_dir, metadata)
        with (
            TemporaryDirectory(prefix="eclypse-", dir="/tmp") as address,
            socket.socket(socket.AF_UNIX) as server,
        ):
            socket_path = str(Path(address) / "control.sock")
            server.bind(socket_path)
            server.listen()
            simulation = Simulation(infra, config)
            for app, strategy in apps:
                simulation.register(app, strategy)
            simulation.start()
            state.update(status="running", socket=socket_path)
            metadata["status"] = "running"
            write_manifest(run_dir, metadata)
            events = {event.name for event in config.events} - {
                START_EVENT,
                STOP_EVENT,
                DRIVING_EVENT,
            }
            _save(folder, state)
            with _completion_notice(simulation, completed) as notice:
                _serve_connections(
                    server, notice, completed, simulation, folder, state, events
                )
    except Exception as exc:
        state.update(status="failed", message=str(exc))
        with suppress(OSError):
            _finish_manifest(state)
        _save(folder, state)
        raise
    finally:
        if simulation is not None and not completed.done():
            with suppress(Exception):
                simulation.stop()


@contextmanager
def _completion_notice(simulation, completed: Future[None]):
    """Wake the control loop on completion without polling the simulator or Ray."""
    reader, writer = socket.socketpair()

    def wait():
        try:
            simulation.wait()
        except BaseException as exc:
            completed.set_exception(exc)
        else:
            completed.set_result(None)
        # The control loop may have closed the socket before the notifier runs.
        with suppress(OSError), writer:
            writer.sendall(b"\0")

    with reader, writer:
        Thread(target=wait, daemon=True).start()
        yield reader


def _finish(simulation, completed: Future[None], folder: Path, state: dict) -> dict:
    error = completed.exception()
    state.update(
        status="failed" if error is not None else "stopped", simulation_status="idle"
    )
    if error is not None:
        state["message"] = str(error)
    with suppress(Exception):
        state["steps_completed"] = simulation.steps_completed
    _finish_manifest(state)
    _save(folder, state)
    return state


def _finish_manifest(state: dict) -> None:
    if run_dir := state.get("run_dir"):
        path = Path(run_dir)
        if data := manifest(path):
            data.update(
                {
                    key: state[key]
                    for key in (
                        "status",
                        "message",
                        "steps_requested",
                        "steps_completed",
                    )
                    if key in state
                }
            )
            write_manifest(path, data)


def _serve_connections(server, notice, completed, simulation, folder, state, events):
    while state["status"] == "running":
        select([server, notice], [], [])
        if completed.done():
            _finish(simulation, completed, folder, state)
            break
        connection, _ = server.accept()
        with connection:
            connection.settimeout(2)
            with connection.makefile("rwb") as stream:
                try:
                    payload = stream.readline(65536)
                except (ConnectionResetError, TimeoutError):
                    continue
                if not payload:
                    continue
                try:
                    action, value = json.loads(payload)
                    reply = _reply(
                        simulation, completed, folder, state, events, action, value
                    )
                except (ValueError, TypeError, TimeoutError) as exc:
                    reply = {"error": str(exc)}
                with suppress(BrokenPipeError, ConnectionResetError, TimeoutError):
                    stream.write((json.dumps(reply) + "\n").encode())
                    stream.flush()


def _reply(simulation, completed, folder, state, events, action, value):
    if completed.done():
        reply = _finish(simulation, completed, folder, state)
    else:
        previous = state.copy()
        reply = _handle(simulation, state, events, action, value)
        stopping = state["status"] == "stopping"
        if stopping:
            _save(folder, state)
        if stopping or state.get("simulation_status") == "idle":
            reply = _finish(simulation, completed, folder, state)
        elif state != previous:
            _save(folder, state)
    if action != "status" and reply["status"] == "failed":
        return {"error": reply["message"], "failed": True}
    if action not in {"status", "stop"} and reply["status"] == "stopped":
        return {"error": "Session is stopped"}
    return reply


def _handle(simulation, state: dict, events: set[str], action: str, value) -> dict:
    if action == "step" and isinstance(value, int) and value > 0:
        simulation.step(count=value)
        state["steps_requested"] += value
        return {
            **state,
            "request": "accepted",
        }
    if action == "trigger" and value in events:
        simulation.trigger(value)
        return {**state, "request": "accepted"}
    if action == "stop":
        simulation.stop(blocking=False)
        state.update(status="stopping", simulation_status="stopping")
        return state
    if action != "status":
        raise ValueError(f"Invalid session command: {action} {value}")
    state["steps_completed"] = simulation.steps_completed
    state["simulation_status"] = simulation.status.name.lower()
    return state


def wait_for_steps(
    project: Path, session_id: str, state: dict, timeout: float | None
) -> dict:
    """Wait on the client so the session can still handle stop and status."""
    target = state["steps_requested"]
    deadline = None if timeout is None else monotonic() + timeout
    while True:
        if state["steps_completed"] >= target:
            return {**state, "request": "completed"}
        if (
            state["status"] not in {"running", "stopping"}
            or state.get("simulation_status") == "idle"
        ):
            reason = state["status"] if state["status"] != "running" else "idle"
            return {**state, "request": "incomplete", "reason": reason}
        remaining = None if deadline is None else deadline - monotonic()
        if remaining is not None and remaining <= 0:
            return {**state, "request": "incomplete", "reason": "timeout"}
        sleep(0.05 if remaining is None else min(0.05, remaining))
        if deadline is not None and (remaining := deadline - monotonic()) <= 0:
            return {**state, "request": "incomplete", "reason": "timeout"}
        try:
            state = request(project, session_id, "status", timeout=remaining)
        except TimeoutError:
            return {**state, "request": "incomplete", "reason": "timeout"}


if __name__ == "__main__":
    os.environ["ECLYPSE_CLI_STDERR"] = "1"
    serve(Path(sys.argv[1]), sys.argv[2])
