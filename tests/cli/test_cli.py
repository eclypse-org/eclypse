"""End-to-end and contract checks for the installed CLI."""

import json
import signal
import subprocess
import sys
from contextlib import suppress
from importlib import import_module
from pathlib import Path
from runpy import run_module
from time import (
    monotonic,
    sleep,
)

import pytest

from eclypse import (
    __version__,
    simulation,
)
from eclypse.cli import sessions
from eclypse.cli.main import main

BASE = [
    "--infrastructure",
    "hierarchical",
    "--set",
    "infrastructure.n=10",
    "--application",
    "sock_shop",
    "--strategy",
    "best_fit",
]


def invoke(capsys, *args, code=0):
    if code:
        with pytest.raises(SystemExit) as error:
            main([*map(str, args), "--output", "json"])
        assert error.value.code == code
    else:
        main([*map(str, args), "--output", "json"])
    capture = capsys.readouterr()
    body = json.loads(capture.out)
    assert body["schema_version"] == 1
    if code == 0:
        assert body["ok"] is True
    if "error" in body:
        assert body["ok"] is False
    return body.get("data", body.get("error"))


def file(project, name, source):
    path = project / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return path


def test_local_workflow(tmp_path, capsys):
    file(
        tmp_path,
        "assets/resources.py",
        """
from eclypse.graph.assets import Additive
node_assets = {"battery": Additive(0, 100, init_fn_or_value=80, functional=False)}
""",
    )
    file(
        tmp_path,
        "policies/battery.py",
        """
from eclypse.policies.degrade import reduce
def drain_battery(factor: float = 0.9):
    return reduce(factor=factor, epochs=2, node_assets=["battery"])
""",
    )
    file(
        tmp_path,
        "events/custom_checkpoint.py",
        """
from eclypse.workflow.event import once_at
@once_at(step=1)
def custom_checkpoint(event):
    from pathlib import Path
    Path(__file__).with_suffix('.called').write_text('checkpoint')
    print("checkpoint from user code")
""",
    )
    file(
        tmp_path,
        "callbacks/custom_notice.py",
        """
from eclypse.workflow.event import EventRole, once_at
@once_at(step=1, role=EventRole.CALLBACK)
def custom_notice(event):
    from pathlib import Path
    Path(__file__).with_suffix('.called').write_text('notice')
""",
    )
    file(
        tmp_path,
        "metrics/custom_battery.py",
        """
from eclypse.report.metrics import infrastructure
__eclypse_aliases__ = {"remaining": "total"}
@infrastructure(name="remaining")
def total(infra, _placement):
    return sum(data["battery"] for _, data in infra.nodes(data=True))
""",
    )
    file(
        tmp_path,
        "backends/battery_frame.py",
        "from eclypse.report.backends import PandasBackend\n"
        "class BatteryFrame(PandasBackend):\n"
        "    name = 'battery_frame'\n"
        "ready_frame = BatteryFrame()\n",
    )
    args = [
        *BASE,
        f"--project={tmp_path}",
        "--node-assets=assets/resources.py",
        "--infrastructure-policy=drain_battery",
        "--event=custom_checkpoint",
        "--callback=custom_notice",
        "--metric=remaining",
        "--set=drain_battery.factor=0.8",
        "--max-steps=2",
        "--run-dir=battery-results",
        "--set=infrastructure.resource_init=asset_init",
        "--seed=22",
        "--reporter=csv",
        "--report-backend=battery_frame",
        "--log-to-file",
    ]
    assert invoke(capsys, "validate", *args) == {
        "valid": True,
        "components_checked": False,
        "checks": "references",
    }
    assert invoke(capsys, "validate", *args, "--check-components")["components_checked"]
    result = invoke(capsys, "run", *args, "--report-summary")
    assert result["status"] == "completed"
    assert (tmp_path / "events/custom_checkpoint.called").read_text() == "checkpoint"
    assert (tmp_path / "callbacks/custom_notice.called").read_text() == "notice"
    assert result["seed"] == 22
    assert result["summary"]
    assert "simulation.log" in result["artifacts"]
    policy = next(item for item in result["components"] if item["kind"] == "policy")
    assert policy["parameters"] == {"factor": 0.8}
    path = tmp_path / "battery-results"
    stored = json.loads((path / "manifest.json").read_text())
    backend = next(item for item in stored["components"] if item["kind"] == "backend")
    backend["module"] = "missing_backend_module"
    (path / "manifest.json").write_text(json.dumps(stored))
    assert invoke(capsys, "report", "summary", path)["status"] == "completed"
    query = ("report", "query", path, "--type=infrastructure", "--metric=remaining")
    queried = invoke(
        capsys,
        *query,
        "--column=value",
        "--limit=1",
        "--project",
        tmp_path,
        "--backend=battery_frame",
    )
    assert queried["rows"][0]["value"] == 800
    later = invoke(
        capsys, *query, "--offset=1", "--project", tmp_path, "--backend=ready_frame"
    )
    assert 0 < later["rows"][0]["value"] < 800
    assert queried["truncated"]
    assert invoke(capsys, "report", "monitor", path)["rows"] == []


def test_discovery_without_imports_and_shadowing(tmp_path, capsys):
    file(tmp_path, "strategies/best_fit.py", "class CustomStrategy: pass\n")
    rows = invoke(capsys, "list", "strategies", "--project", tmp_path)
    assert any(r["name"] == "best_fit" and not r["shadowed"] for r in rows)
    assert (
        invoke(capsys, "describe", "strategy", "best_fit", "--project", tmp_path)[
            "origin"
        ]
        == "builtin"
    )
    file(
        tmp_path,
        "strategies/best_fit.py",
        """
raise ImportError("from the locally selected strategy")
class BestFit:
    pass
""",
    )
    rows = invoke(capsys, "list", "strategies", "--project", tmp_path)
    assert any(r["name"] == "best_fit" and r["shadowed"] for r in rows)
    assert (
        invoke(
            capsys, "describe", "strategy", "best_fit", "--project", tmp_path, code=3
        )["message"]
        == "from the locally selected strategy"
    )
    random_strategy = invoke(capsys, "describe", "strategy", "random")
    assert random_strategy["signature"].startswith("(spread")
    assert random_strategy["parameters"][0] == {
        "name": "spread",
        "kind": "positional_or_keyword",
        "type": "bool",
        "required": False,
        "default": False,
    }
    assert (
        invoke(capsys, "describe", "strategy", "absent", code=2)["code"]
        == "invalid_input"
    )


def test_decorated_metrics_expose_their_signature(tmp_path, capsys):
    metric = invoke(capsys, "describe", "metric", "response_time")
    assert [p["name"] for p in metric["parameters"]] == ["app", "placement", "infr"]
    assert metric["description"].startswith("Return the response time")

    file(
        tmp_path,
        "metrics/seeded_noise.py",
        """
from eclypse.report import metrics

@metrics.simulation
class SeededNoise:
    def __init__(self, seed: int, scale: float = 1.0):
        self.seed, self.scale = seed, scale

    def __call__(self, event=None):
        return self.seed * self.scale
""",
    )
    validate = ["validate", *BASE, "--project", tmp_path, "--max-steps", 1]
    validate += ["--check-components", "--metric", "seeded_noise", "--set"]
    invoke(capsys, *validate, "seeded_noise.scale=2")
    error = invoke(capsys, *validate, "seeded_noise.scal=2", code=2)
    assert "unexpected keyword argument 'scal'" in error["message"]


def test_session_across_processes(tmp_path, capsys):
    file(
        tmp_path,
        "events/local_checkpoint.py",
        """
from eclypse.workflow.event import once_at
@once_at(step=50)
def local_checkpoint(event=None):
    from pathlib import Path
    Path(__file__).with_suffix('.called').touch()
""",
    )
    project = ["--project", tmp_path]
    state = invoke(
        capsys,
        "session",
        "start",
        *BASE,
        *project,
        "--event",
        "local_checkpoint",
        "--metric=alive_nodes",
        "--report-backend=polars_lazy",
    )
    session_id = state["session_id"]
    assert state["status"] == "starting"
    deadline = monotonic() + 10
    while (ready := invoke(capsys, "session", "status", *project))[
        "status"
    ] == "starting":
        assert monotonic() < deadline
        sleep(0.05)
    assert ready["status"] == "running"
    manifest_path = Path(ready["run_dir"]) / "manifest.json"
    assert json.loads(manifest_path.read_text())["status"] == "running"
    try:
        assert (
            invoke(capsys, "session", "list", *project)[0]["session_id"] == session_id
        )
        assert (
            "requires --wait"
            in invoke(capsys, "session", "step", "--timeout=1", *project, code=2)[
                "message"
            ]
        )
        assert invoke(capsys, "session", "step", *project)["request"] == "accepted"
        stepped = invoke(capsys, "session", "step", "--count", 2, "--wait", *project)
        assert stepped["request"] == "completed"
        assert stepped["steps_completed"] == stepped["steps_requested"] == 3
        assert invoke(capsys, "session", "status", *project)["steps_completed"] == 3
        triggered = invoke(capsys, "session", "trigger", "local_checkpoint", *project)
        assert triggered["request"] == "accepted"
        deadline = monotonic() + 10
        while not (tmp_path / "events/local_checkpoint.called").is_file():
            assert monotonic() < deadline
            sleep(0.05)
        assert invoke(
            capsys, "session", "trigger", session_id, "unknown", *project, code=2
        )
    finally:
        assert invoke(capsys, "session", "stop", *project)["status"] == "stopped"
    invoke(capsys, "session", "status", *project, code=2)
    assert (
        invoke(capsys, "session", "status", session_id, *project)["status"] == "stopped"
    )
    assert invoke(capsys, "session", "step", session_id, *project, code=2)
    manifest = json.loads(manifest_path.read_text())
    assert manifest["session_id"] == session_id
    assert manifest["steps_completed"] == 3
    assert manifest["config"]["report_backend"] == "polars_lazy"
    assert invoke(capsys, "report", "summary", ready["run_dir"])["status"] == "stopped"


def test_session_step_timeout_returns_progress(capsys, monkeypatch):
    state = {"session_id": "a" * 12, "steps_requested": 2, "steps_completed": 1}
    monkeypatch.setattr(sessions, "request", lambda *_args: state)
    monkeypatch.setattr(
        sessions, "wait_for_steps", lambda *_args: {**state, "request": "incomplete"}
    )
    result = invoke(capsys, "session", "step", "--wait", "--timeout=0.1", code=4)
    assert result["code"] == "step_incomplete"
    assert result["details"] == {**state, "request": "incomplete"}


def test_session_stop_timeout_is_optional(capsys, monkeypatch):
    def request(_project, _id, _action, *, timeout):
        if timeout is not None:
            raise TimeoutError
        return {"status": "stopped"}

    monkeypatch.setattr(sessions, "request", request)
    session_id = "a" * 12
    assert invoke(capsys, "session", "stop", session_id)["status"] == "stopped"
    result = invoke(capsys, "session", "stop", session_id, "--timeout=1", code=4)
    assert session_id in result["message"]
    with pytest.raises(SystemExit) as error:
        main(["session", "stop", session_id, "--timeout=1"])
    assert error.value.code == 4
    assert f"Session id: {session_id}" in capsys.readouterr().err


def test_scaffold_and_schema(tmp_path, capsys):
    created = invoke(capsys, "init", tmp_path)
    assert created["file"].endswith("node_count.py")
    invoke(capsys, "init", tmp_path, code=2)
    schema = invoke(capsys, "schema", "report query")
    assert any(
        param["flags"] == ["--type"] and param["required"]
        for param in schema["parameters"]
    )
    assert "session" in invoke(capsys, "schema")["commands"]
    invoke(capsys, "schema", "invalid", code=2)


def test_experiment_options_match_the_command_schema(capsys):
    fields = {
        command: {
            param["name"] for param in invoke(capsys, "schema", command)["parameters"]
        }
        for command in ("run", "validate", "session start")
    }
    assert "check_components" in fields["validate"] - fields["run"]
    assert "report_summary" in fields["run"] - fields["validate"]
    assert fields["run"] - fields["session start"] == {
        "report_summary",
        "max_steps",
        "timeout",
        "step_every_ms",
    }
    assert (
        "--check-components"
        in invoke(capsys, "run", *BASE, "--check-components", code=2)["message"]
    )


@pytest.mark.parametrize(
    "extra",
    [
        ["--set", "bad"],
        ["--set", "infrastructure.n=[]"],
        ["--set", "infrastructure.not_a_parameter=1"],
        ["--set", "infrastructure.n=11"],
        ["--metric", "no_such_metric"],
        ["--node-assets", "missing.py"],
        ["--remote"],
        ["--ray-address=local"],
        ["--timeout", "1"],
        ["--report-format", "toml"],
        ["--default-strategy", "random"],
        ["--application-policy", "nobody:degrade.reduce"],
        ["--application-strategy=:best_fit"],
        ["--max-steps", "-1"],
    ],
)
def test_errors(capsys, extra):
    error = invoke(
        capsys,
        "validate",
        *BASE,
        "--max-steps",
        "1",
        "--check-components",
        *extra,
        code=2,
    )
    assert error["message"]


def test_python_entrypoint_has_machine_output(capfd, monkeypatch):
    completed = subprocess.run(
        [sys.executable, "-m", "eclypse", "list", "strategies", "--output=json"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(completed.stdout)["ok"] is True
    monkeypatch.setattr(sys, "argv", ["eclypse", "list", "strategies", "--output=json"])
    run_module("eclypse", run_name="__main__")
    assert json.loads(capfd.readouterr().out)["ok"] is True
    assert import_module("eclypse.__main__").main is main


def test_local_graph_extensions_and_multiple_applications(tmp_path, capsys):
    file(
        tmp_path,
        "algorithms/custom_path.py",
        """
import networkx as nx
def custom_path(graph, source, target):
    with open(__file__ + ".called", "a") as trace:
        trace.write("called")
    return nx.shortest_path(graph, source, target)
""",
    )
    file(
        tmp_path,
        "aggregators/custom_cost.py",
        "def custom_cost(values):\n"
        "    with open(__file__ + '.called', 'a') as trace: trace.write('called')\n"
        "    return sum(values)",
    )
    file(
        tmp_path,
        "assets/custom_assets.py",
        """
from eclypse.graph.assets import Additive
def transport_cost(value: int = 5):
    return Additive(0, 10, init_fn_or_value=value, functional=False)
""",
    )
    file(
        tmp_path,
        "metrics/transport.py",
        """
from eclypse.report.metrics import infrastructure
@infrastructure(name="transport")
def transport(infra, _placement):
    source, target = next(iter(infra.edges))
    return infra.path_resources(source, target)["transport_cost"]
""",
    )
    args = [
        "run",
        "--project",
        tmp_path,
        "--infrastructure",
        "hierarchical",
        "--set",
        "infrastructure.n=10",
        "--set",
        "infrastructure.resource_init=asset_init",
        "--edge-asset",
        "transport_cost",
        "--set",
        "transport_cost.value=4",
        "--path-algorithm",
        "custom_path",
        "--path-aggregator",
        "transport_cost=custom_cost",
        "--metric",
        "transport",
        "--application",
        "shop=sock_shop",
        "--set",
        "shop.application_id=Shop",
        "--application",
        "api=crud_api",
        "--set",
        "api.application_id=API",
        "--application-strategy",
        "Shop:random",
        "--application-strategy",
        "api:best_fit",
        "--run-dir",
        "ext",
        "--max-steps",
        "1",
    ]
    assert invoke(capsys, "validate", *args[1:])["valid"]
    result = invoke(capsys, *args, "--report-summary")
    assert result["application_ids"] == ["Shop", "API"]
    assert result["summary"]
    assert invoke(capsys, "report", "summary", tmp_path / "ext")["summary"]
    assert invoke(
        capsys,
        "report",
        "query",
        tmp_path / "ext",
        "--type=infrastructure",
        "--where=callback_id=transport",
        "--where=callback_id=absent",
        "--where=value=4",
        "--column=value",
    )["rows"] == [{"value": 4}]
    assert (tmp_path / "algorithms/custom_path.py.called").read_text().splitlines()
    assert (tmp_path / "aggregators/custom_cost.py.called").read_text().splitlines()
    assert (
        "Use application alias 'shop'"
        in invoke(capsys, *args, "--application-node-asset=Shop:cpu", code=2)["message"]
    )
    replacements = {
        "shop.application_id=Shop": "shop.application_id=Store",
        "Shop:random": "Store:random",
        "api=crud_api": "Store=crud_api",
        "api.application_id=API": "Store.application_id=API",
        "api:best_fit": "API:best_fit",
    }
    assert (
        "Ambiguous application target: Store"
        in invoke(capsys, *(replacements.get(arg, arg) for arg in args), code=2)[
            "message"
        ]
    )


def test_polars_lazy_report(tmp_path, capsys):
    result = invoke(
        capsys,
        "run",
        *BASE,
        "--max-steps=2",
        f"--run-dir={tmp_path / 'polars'}",
        "--report-format=parquet",
        "--report-backend=polars_lazy",
        "--metric=alive_nodes",
    )
    query = ("report", "query", result["run_dir"], "--type=infrastructure")
    page = ("--column=value", "--limit=1")
    first = invoke(capsys, *query, *page, "--backend=polars_lazy", "--where=value=10.0")
    final = invoke(capsys, *query, "--limit=1", "--offset=1")
    assert first["rows"] == [{"value": 10}]
    assert type(first["rows"][0]["value"]) is int
    assert [row["value"] for row in final["rows"]] == [10]
    assert first["truncated"] and not final["truncated"]
    wide = invoke(capsys, *query, "--limit=4294967296")
    assert len(wide["rows"]) == 2 and not wide["truncated"]
    invoke(capsys, *query, "--application=F", code=2)
    assert "COLUMN=VALUE" in invoke(capsys, *query, "--where=bad", code=2)["message"]
    assert (
        "Unknown columns"
        in invoke(capsys, *query, "--where=node_id=a", code=2)["message"]
    )
    invoke(capsys, "report", "query", result["run_dir"], "--type=invalid", code=2)


@pytest.mark.parametrize("backend", ["polars", "polars_lazy"])
def test_polars_csv_report_preserves_placement(tmp_path, capsys, backend):
    file(
        tmp_path,
        "csv/service.csv",
        "timestamp,event_id,n_event,callback_id,application_id,service_id,value\n"
        "0,step,1,placement,shop,cart,edge-a\n"
        "0,step,2,placement,shop,cart,EMPTY\n"
        "0,step,3,latency,shop,cart,2.5\n",
    )
    report = invoke(
        capsys,
        "report",
        "query",
        tmp_path,
        "--type=service",
        "--format=csv",
        f"--backend={backend}",
        "--column=value",
    )
    assert report["rows"] == [{"value": "edge-a"}, {"value": "EMPTY"}, {"value": "2.5"}]

    file(
        tmp_path,
        "csv/service.csv",
        "timestamp,event_id,n_event,callback_id,application_id,service_id,value\n"
        + "".join(f"0,step,{n},latency,shop,cart,2.5\n" for n in range(100))
        + "0,step,100,placement,shop,cart,edge-a\n"
        + "0,step,101,placement,shop,cart,EMPTY\n",
    )
    query = (
        "report",
        "query",
        tmp_path,
        "--type=service",
        "--format=csv",
        f"--backend={backend}",
        "--column=value",
        "--offset=99",
    )
    report = invoke(
        capsys, *query, "--set", f'{backend}.schema_overrides={{"value":"String"}}'
    )
    assert report["rows"] == [{"value": "2.5"}, {"value": "edge-a"}, {"value": "EMPTY"}]
    for override, message in (
        ('{"value":"Unknown"}', "Unknown Polars type 'Unknown' for column 'value'"),
        ('["String"]', "schema_overrides must map column names to Polars types"),
    ):
        error = invoke(
            capsys, *query, "--set", f"{backend}.schema_overrides={override}", code=2
        )
        assert message in error["message"]


def test_output_modes(capsys, tmp_path):
    main(["--version"])
    assert capsys.readouterr().out.strip() == __version__
    main(["list", "callbacks"])
    assert "No results." in capsys.readouterr().out
    main(["list", "strategies"])
    assert "best_fit" in capsys.readouterr().out
    main(["describe", "strategy", "best_fit"])
    assert "BestFit" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["--output=bad", "list"])
    assert "text or json" in capsys.readouterr().err
    invoke(capsys, "list", "unknown", code=2)
    invoke(capsys, "list", "--project", tmp_path / "missing", code=2)
    invoke(capsys, "run", "--max-steps", 1, code=2)
    for timeout in ("nan", "inf"):
        error = invoke(capsys, "run", *BASE, f"--timeout={timeout}", code=2)
        assert error["code"] == "invalid_input"
    invoke(capsys, "session", "start", *BASE, "--max-steps", 1, code=2)


@pytest.mark.parametrize(
    ("relative", "source", "extra", "message"),
    [
        (
            "policies/not_policy.py",
            "def not_policy(): return None",
            ["--infrastructure-policy", "not_policy"],
            "return a policy",
        ),
        (
            "assets/not_asset.py",
            "def not_asset(): return None",
            ["--node-asset", "not_asset"],
            "produce Asset",
        ),
        (
            "callbacks/wrong_role.py",
            "from eclypse.workflow.event import once_at\n"
            "@once_at(step=1)\ndef wrong_role(e): pass",
            ["--callback", "wrong_role"],
            "expected 'callback'",
        ),
        (
            "events/remote_only.py",
            "from eclypse.workflow.event import once_at\n"
            "@once_at(step=1, remote=True)\ndef remote_only(e): pass",
            ["--event", "remote_only"],
            "require --remote",
        ),
        (
            "reporters/not_reporter.py",
            "not_reporter = 3",
            ["--reporter", "not_reporter"],
            "Reporter class",
        ),
        (
            "aggregators/not_callable.py",
            "not_callable = 1",
            ["--path-aggregator", "cpu=not_callable"],
            "must be callable",
        ),
        (
            "strategies/not_strategy.py",
            "not_strategy = 1",
            ["--application-strategy", "not_strategy"],
            "must be callable",
        ),
        (
            "assets/invalid.py",
            "node_assets = {}",
            ["--edge-assets", "assets/invalid.py"],
            "must export edge_assets",
        ),
        (
            "assets/duplicated.py",
            "from eclypse.graph.assets.defaults import cpu\n"
            "node_assets = {'cpu': cpu()}",
            ["--node-assets", "assets/duplicated.py", "--node-asset", "cpu"],
            "Duplicate node assets",
        ),
        (
            "events/immutable.py",
            "from eclypse.workflow.event import once_at\n"
            "@once_at(step=1)\ndef immutable(e): pass",
            ["--event", "immutable", "--set", "immutable.bad=3"],
            "already configured",
        ),
    ],
)
def test_component_rejections(tmp_path, capsys, relative, source, extra, message):
    file(tmp_path, relative, source)
    result = invoke(
        capsys,
        "validate",
        *BASE,
        "--project",
        tmp_path,
        "--max-steps",
        1,
        "--check-components",
        *extra,
        code=2,
    )
    assert message in result["message"]


def test_imported_graphs(tmp_path, capsys):
    infra = tmp_path / "network.json"
    app = tmp_path / "app.json"
    graph_format = "--format=eclypse-json"
    invoke(
        capsys,
        "graph",
        "export",
        "infrastructure",
        "hierarchical",
        infra,
        "--set=infrastructure.n=10",
    )
    assert invoke(capsys, "graph", "import", "infrastructure", infra)["nodes"] == 10
    converted = tmp_path / "network.gml"
    convert = (
        "graph",
        "convert",
        "infrastructure",
        infra,
        converted,
    )
    invoke(capsys, *convert)
    assert converted.exists()
    invoke(capsys, *convert, code=2)
    rejected = tmp_path / "unsupported.json"
    invoke(
        capsys,
        "graph",
        "convert",
        "infrastructure",
        infra,
        rejected,
        "--from=eclypse-json",
        "--to=unsupported",
        code=2,
    )
    assert not rejected.exists()
    formats = invoke(capsys, "graph", "formats", "application")
    assert "docker-compose" in formats["import"] and "eclypse-json" in formats["export"]
    invoke(capsys, "graph", "export", "application", "sock_shop", app, graph_format)
    assert (
        "Destination already exists"
        in invoke(capsys, "graph", "export", "application", "sock_shop", app, code=2)[
            "message"
        ]
    )
    args = [
        f"--infrastructure-file={infra}",
        f"--application-file={app}",
        "--application-strategy=best_fit",
        "--max-steps=1",
        f"--project={tmp_path}",
        "--run-dir=imported",
    ]
    run = invoke(capsys, "run", *args, "--report-summary")
    assert run["application_ids"] == ["SockShop"] and run["summary"] is None
    assert invoke(capsys, "report", "summary", run["run_dir"])["summary"] is None
    for action in ("validate", "run"):
        rejected = invoke(
            capsys, action, *args, "--application-node-asset", "cpu", code=2
        )
        assert "asset options require a named --application" in rejected["message"]
    assert (
        "--communication requires"
        in invoke(capsys, "validate", *args, "--communication=mpi", code=2)["message"]
    )
    assert (
        "More than one strategy for SockShop"
        in invoke(
            capsys, "run", *args, "--application-strategy=SockShop:best_fit", code=2
        )["message"]
    )
    assert (
        "Unknown application target"
        in invoke(
            capsys, "run", *args, "--application-policy=missing:degrade.reduce", code=2
        )["message"]
    )
    mixed = [arg for arg in args if arg != "--application-strategy=best_fit"]
    assert (
        "SockShop: Application asset options require"
        in invoke(
            capsys,
            "run",
            *mixed,
            "--application=crud_api",
            "--strategy=best_fit",
            "--application-edge-asset=SockShop:bandwidth",
            code=2,
        )["message"]
    )
    invoke(capsys, "run", *args, code=2)
    assert (
        "Graph constructor"
        in invoke(capsys, "run", *args, "--node-asset", "cpu", code=2)["message"]
    )
    invoke(
        capsys, "graph", "export", "bad", "foo", app, "--format", "eclypse-json", code=2
    )
    invoke(capsys, "graph", "import", "bad", infra, "--format", "eclypse-json", code=2)
    invoke(
        capsys,
        "graph",
        "convert",
        "bad",
        infra,
        app,
        "--from",
        "gml",
        "--to",
        "gml",
        code=2,
    )


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (
            ["--application", "another=crud_api", "--application-strategy", "random"],
            "with multiple",
        ),
        (["--application", "another=sock_shop"], "IDs must be unique"),
        (
            ["--application-strategy", "random", "--application-strategy", "best_fit"],
            "More than one",
        ),
        (["--path-aggregator", "bad"], "ASSET=NAME"),
        (["--node-asset", "cpu", "--node-asset", "cpu"], "Duplicate node assets"),
        (["--reporter", "csv", "--reporter", "csv"], "Duplicate reporter"),
        (["--application=sock_shop=crud_api"], "Application aliases must be unique"),
        (["--application-format=eclypse-json"], "--application-format requires"),
        (["--infrastructure-policy=compose.chain"], "requires policy callables"),
    ],
)
def test_graph_composition_rejections(capsys, extra, message):
    result = invoke(capsys, "run", *BASE, "--max-steps", 1, *extra, code=2)
    assert message in result["message"]


def test_infrastructure_only_run_imports_registered_aggregator(tmp_path, capsys):
    from eclypse.graph import Infrastructure  # noqa: PLC0415
    from eclypse.io import (  # noqa: PLC0415
        InfrastructureContext,
        dump_infrastructure,
    )

    file(
        tmp_path,
        "aggregators/sum_latency.py",
        "def sum_latency(values): return sum(values)\n",
    )
    graph = Infrastructure("demo", path_assets_aggregators={"latency": sum})
    graph.add_node("node")
    source = tmp_path / "network.json"
    context = InfrastructureContext(path_assets_aggregators={"sum_latency": sum})
    dump_infrastructure(graph, source, infrastructure_context=context)
    options = ("--project", tmp_path, "--infrastructure-file", source, "--max-steps=1")
    error = invoke(capsys, "validate", *options, "--check-components", code=2)
    assert "Unknown path aggregator: sum_latency" in error["message"]
    file(
        tmp_path,
        "aggregators/max_latency.py",
        "def max_latency(values): return max(values)\n",
    )
    error = invoke(
        capsys,
        "validate",
        *options,
        "--check-components",
        "--path-aggregator=latency=sum_latency",
        "--path-aggregator=sum_latency=max_latency",
        code=2,
    )
    assert "Ambiguous path aggregator name: sum_latency" in error["message"]
    run = invoke(
        capsys,
        "run",
        *options,
        "--path-aggregator=latency=sum_latency",
        "--metric=alive_nodes",
    )
    assert run["application_ids"] == []
    assert run["status"] == "completed"
    report = invoke(
        capsys,
        "report",
        "query",
        run["run_dir"],
        "--type=infrastructure",
        "--column=value",
    )
    assert report["rows"] == [{"value": 1}]


def test_workflow_application_is_discoverable_and_configurable(
    tmp_path, capsys, monkeypatch
):
    from eclypse.builders import workflow as builders  # noqa: PLC0415
    from eclypse.graph import Application  # noqa: PLC0415

    assert (
        invoke(capsys, "describe", "application", "workflow")["symbol"]
        == "get_workflow"
    )
    calls = []

    def build(workflow: str, num_tasks: int):
        calls.append((workflow, num_tasks))
        return Application(workflow)

    monkeypatch.setattr(builders, "get_workflow", build)
    validated = invoke(
        capsys,
        "validate",
        *BASE[:4],
        "--project",
        tmp_path,
        "--application=workflow",
        "--set=application.workflow=montage",
        "--set=application.num_tasks=25",
        "--application-strategy=montage:best_fit",
        "--max-steps=1",
        "--check-components",
    )
    assert validated["components_checked"]
    assert calls == [("montage", 25)]


def test_callback_failure_is_reported_by_run(tmp_path, capsys):
    file(
        tmp_path,
        "callbacks/broken_callback.py",
        "from eclypse.workflow.event import EventRole, once_at\n"
        "@once_at(step=1, role=EventRole.CALLBACK)\n"
        "def broken_callback(event):\n"
        "    raise ValueError('callback failed')\n",
    )
    error = invoke(
        capsys,
        "run",
        *BASE,
        "--project",
        tmp_path,
        "--callback",
        "broken_callback",
        "--max-steps",
        2,
        code=4,
    )
    path = next((tmp_path.resolve() / "runs").iterdir())
    assert error["details"] == {
        "run_dir": str(path),
        "manifest": str(path / "manifest.json"),
    }
    stored = json.loads((path / "manifest.json").read_text())
    assert error["code"] == "runtime_error"
    assert stored["status"] == "failed"
    assert "callback failed" in stored["message"]

    project = ("--project", tmp_path)
    session = invoke(
        capsys, "session", "start", *BASE, *project, "--callback", "broken_callback"
    )
    session_id = session["session_id"]
    deadline = monotonic() + 10
    while (
        invoke(capsys, "session", "status", session_id, *project)["status"]
        == "starting"
    ):
        assert monotonic() < deadline
        sleep(0.05)
    error = invoke(
        capsys, "session", "step", session_id, "--wait", "--timeout=2", *project, code=4
    )
    assert error["code"] == "step_incomplete"
    assert error["details"]["reason"] == "failed"
    assert "callback failed" in error["message"]
    failed_manifest = Path(error["details"]["run_dir"]) / "manifest.json"
    assert json.loads(failed_manifest.read_text())["status"] == "failed"
    invoke(capsys, "session", "status", *project, code=2)


def test_native_signal_and_runtime_failures(tmp_path, capsys, monkeypatch):
    class FailingSimulation:
        def __init__(self, _infra, _config):
            pass

        def register(self, *_args):
            pass

        def stop(self):
            pass

        def run(self):
            raise RuntimeError("reporter error")

    monkeypatch.setattr(simulation, "Simulation", FailingSimulation)
    args = ["run", *BASE, "--max-steps", 1, "--project", tmp_path, "--run-dir"]
    assert invoke(capsys, *args, "failed", code=4)["message"] == "reporter error"
    assert (
        json.loads((tmp_path / "failed" / "manifest.json").read_text())["status"]
        == "failed"
    )

    def interrupted(_sim):
        with suppress(KeyboardInterrupt):
            signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(FailingSimulation, "run", interrupted)
    result = invoke(capsys, *args, "interrupted", code=130)
    assert result["code"] == "interrupted"
    assert result["details"]["run_dir"] == str(tmp_path.resolve() / "interrupted")


@pytest.mark.parametrize("remote", ["--remote", "--remote-bootstrap=default"])
def test_validate_component_composition_without_starting_remote(
    tmp_path, capsys, remote
):
    file(
        tmp_path, "aggregators/path_sum.py", "def path_sum(values): return sum(values)"
    )
    result = invoke(
        capsys,
        "validate",
        *BASE,
        "--project",
        tmp_path,
        "--path-aggregator",
        "latency=path_sum",
        "--application-node-asset",
        "cpu",
        "--step-every-ms",
        1,
        remote,
        "--ray-address=local",
        "--communication",
        "mpi",
        "--max-steps",
        1,
        "--check-components",
    )
    assert result["components_checked"]
    for action in ("validate", "run"):
        result = invoke(
            capsys,
            action,
            *BASE,
            "--project",
            tmp_path,
            "--max-steps",
            1,
            "--path-aggregator",
            "latency=path_sum",
            "--path-aggregator",
            "latency=path_sum",
            code=2,
        )
        assert "unique --path-aggregator" in result["message"]
    invoke(
        capsys,
        "validate",
        *BASE,
        "--max-steps",
        1,
        "--path-aggregator",
        "not_an_assignment",
        code=2,
    )


def test_prebuilt_infrastructure_requires_application_strategy(tmp_path, capsys):
    file(
        tmp_path,
        "infrastructures/ready_infra.py",
        """
from eclypse.graph import Infrastructure
ready_infra = Infrastructure(infrastructure_id="ready")
ready_infra.add_node("host")
""",
    )
    result = invoke(
        capsys,
        "validate",
        "--project",
        tmp_path,
        "--infrastructure",
        "ready_infra",
        "--application",
        "sock_shop",
        "--max-steps",
        1,
        "--check-components",
        code=2,
    )
    assert "Supply --strategy" in result["message"]


def test_construction_interrupt_and_environment_restore(tmp_path, capsys, monkeypatch):
    def interrupt(_infra, _config):
        signal.raise_signal(signal.SIGINT)

    monkeypatch.setenv("ECLYPSE_CLI_STDERR", "previous")
    monkeypatch.setattr(simulation, "Simulation", interrupt)
    result = invoke(
        capsys,
        "run",
        *BASE,
        "--max-steps",
        1,
        "--run-dir",
        tmp_path / "aborted",
        code=130,
    )
    assert result["code"] == "interrupted"
    assert (
        json.loads((tmp_path / "aborted/manifest.json").read_text())["status"]
        == "interrupted"
    )
    import os  # noqa: PLC0415

    assert os.environ["ECLYPSE_CLI_STDERR"] == "previous"


def test_summary_of_missing_run(tmp_path, capsys):
    result = invoke(capsys, "report", "summary", tmp_path / "missing", code=2)
    assert "No csv report" in result["message"]
    assert (
        "Run directory not found"
        in invoke(capsys, "report", "monitor", tmp_path / "missing", code=2)["message"]
    )
    file(
        tmp_path,
        "json/service.jsonl",
        '{"timestamp":"2026-01-01","event_name":"monitor","event_idx":1,'
        '"callback_name":"service_monitor","data":["app","service",{"latency":Infinity}]}\n',
    )
    row = invoke(capsys, "report", "monitor", tmp_path)["rows"][0]
    assert {"latency": None} in row.values()
    main(["--output=json", "report", "monitor", "--", str(tmp_path)])
    assert json.loads(capsys.readouterr().out)["data"]["rows"]


def test_run_rejects_directory_changed_during_preparation(
    tmp_path, capsys, monkeypatch
):
    original = simulation.SimulationConfig._resolve_path

    def competing_run(path):
        path.mkdir(parents=True)
        return original(path)

    monkeypatch.setattr(
        simulation.SimulationConfig, "_resolve_path", staticmethod(competing_run)
    )
    error = invoke(
        capsys,
        "run",
        *BASE,
        "--project",
        tmp_path,
        "--run-dir=claimed",
        "--max-steps=1",
        code=2,
    )
    assert "Run directory already exists" in error["message"]


def test_repeated_asset_file_cannot_overwrite_asset_names(tmp_path, capsys):
    path = file(
        tmp_path,
        "assets/local.py",
        "from eclypse.graph.assets import Additive\n"
        "node_assets = {'cpu': Additive(0, 10)}\n",
    )
    error = invoke(
        capsys,
        "run",
        *BASE,
        "--project",
        tmp_path,
        "--max-steps=1",
        "--node-assets",
        path,
        "--node-assets",
        path,
        code=2,
    )
    assert "Duplicate node assets: cpu" in error["message"]


def test_reference_validation_rejects_unknown_set_target(capsys):
    result = invoke(
        capsys, "validate", *BASE, "--set", "typo.n=2", "--max-steps", 1, code=2
    )
    assert "Unknown --set target(s): typo" in result["message"]


def test_reference_validation_requires_strategy_for_each_named_app(capsys):
    args = [*BASE[:-2], "--max-steps", 1]
    for action in ("validate", "run"):
        result = invoke(capsys, action, *args, code=2)
        assert "Supply --strategy" in result["message"]
    assert invoke(capsys, "validate", *args, "--application-strategy", "best_fit")[
        "valid"
    ]
