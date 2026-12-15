"""Typer commands and the versioned CLI output contract."""

from __future__ import annotations

import inspect
import json
import os
import sys
from contextlib import (
    contextmanager,
    nullcontext,
    redirect_stdout,
)
from math import isfinite
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    ClassVar,
    cast,
)

import typer
from rich.console import Console
from rich.table import Table
from typer._click.exceptions import UsageError as ClickUsageError
from typer.core import (
    TyperArgument,
    TyperCommand,
    TyperOption,
)

from eclypse import __version__
from eclypse.cli import (
    results,
    sessions,
)
from eclypse.cli.components import (
    FOLDERS,
    ComponentResolver,
    parse_value,
    resolve,
)
from eclypse.cli.errors import CommandError
from eclypse.cli.execution import (
    Experiment,
    run_experiment,
)

if TYPE_CHECKING:
    from eclypse.graph.asset_graph import AssetGraph
    from eclypse.utils.types import GraphKind

INTERRUPTED = 130

app = typer.Typer(
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    add_completion=False,
    epilog="Use --output json on any command for machine-readable results.",
)
report_app = typer.Typer(no_args_is_help=True, help="Inspect run results.")
graph_app = typer.Typer(no_args_is_help=True, help="Import, export and convert graphs.")
session_app = typer.Typer(no_args_is_help=True, help="Control a manual simulation.")
app.add_typer(report_app, name="report")
app.add_typer(graph_app, name="graph")
app.add_typer(session_app, name="session")


class UsageError(ValueError):
    """Invalid CLI input."""


def finite_timing(value: float | None) -> float | None:
    """Reject non-finite times before dispatching the command."""
    if value is not None and not isfinite(value):
        raise UsageError("Timing options require a finite number")
    return value


def emit(context: typer.Context, data: Any) -> None:
    """Write a structured result or its terminal presentation."""
    mode, stream = context.find_root().obj
    if mode == "json":
        print(
            results.encode_json({"schema_version": 1, "ok": True, "data": data}),
            file=stream,
        )
        return
    console = Console(file=stream, markup=False, highlight=False)
    if isinstance(data, list):
        if not data:
            console.print("No results.")
            return
        table = Table()
        for key in data[0]:
            table.add_column(key.replace("_", " ").title())
        for row in data:
            table.add_row(*(str(row.get(key, "")) for key in data[0]))
        console.print(table)
    else:
        for key, value in data.items():
            console.print(f"{key.replace('_', ' ').capitalize()}: {value}")


def project_path(project: Path, *, import_local: bool = True) -> Path:
    """Resolve the project root before importing local code."""
    project = project.resolve()
    if not project.is_dir():
        raise UsageError(f"Project directory not found: {project}")
    if import_local:
        sys.path.insert(0, str(project))
    return project


def _version(value: bool) -> None:
    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def root(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            help="Show the ECLYPSE version.",
            is_eager=True,
            callback=_version,
        ),
    ] = False,
) -> None:
    """Compose and run cloud-edge simulations and emulations."""


def category(kind: str) -> str:
    """Accept the singular or directory name of a component category."""
    names = {**{k: k for k in FOLDERS}, **{v: k for k, v in FOLDERS.items()}}
    if kind not in names:
        raise UsageError(f"Unknown component type: {kind}")
    return names[kind]


@app.command("list")
def list_components(
    ctx: typer.Context,
    kind: Annotated[str, typer.Argument()] = "",
    project: Path = Path("."),
):
    """List built-in and local component names without importing local files."""
    resolver = ComponentResolver(project_path(project))
    kinds = [category(kind)] if kind else FOLDERS
    emit(ctx, [row for item in kinds for row in resolver.catalog(item)])


@app.command()
def describe(ctx: typer.Context, kind: str, name: str, project: Path = Path(".")):
    """Show a selected component's origin, signature and documentation."""
    item = resolve(project_path(project), category(kind), name)
    component = item.load()
    signature = inspect.signature(component) if callable(component) else None
    emit(
        ctx,
        {
            "name": name,
            "origin": "local" if item.local else "builtin",
            "module": item.source,
            "symbol": item.symbol,
            "identity": getattr(component, "id", getattr(component, "name", None)),
            "signature": str(signature) if signature is not None else None,
            "parameters": [
                {
                    "name": p.name,
                    "kind": p.kind.name.lower(),
                    "type": (
                        None
                        if p.annotation is p.empty
                        else p.annotation
                        if isinstance(p.annotation, str)
                        else inspect.formatannotation(p.annotation)
                    ),
                    "required": p.default is p.empty
                    and p.kind not in {p.VAR_POSITIONAL, p.VAR_KEYWORD},
                    **({"default": p.default} if p.default is not p.empty else {}),
                }
                for p in (
                    signature.parameters.values() if signature is not None else ()
                )
            ],
            "description": inspect.getdoc(component),
        },
    )


class ExperimentCommand(TyperCommand):
    """Expose the options used by each command while sharing one callback."""

    _excluded_options: ClassVar[dict[str, set[str]]] = {
        "run": {"check_components"},
        "validate": {"report_summary"},
        "start": {
            "check_components",
            "report_summary",
            "max_steps",
            "timeout",
            "step_every_ms",
        },
    }

    def __init__(self, *, name: str, **kwargs: Any):
        """Filter the same parameters for parsing, help and schema generation."""
        excluded = self._excluded_options[name]
        kwargs["params"] = [p for p in kwargs["params"] if p.name not in excluded]
        super().__init__(name=name, **kwargs)


@app.command(
    "run",
    cls=ExperimentCommand,
    help=(
        "Compose and run a simulation.\n\n"
        "Example:\n"
        "  eclypse run --infrastructure hierarchical --set infrastructure.n=20 \\\n"
        "    --application sock_shop --strategy best_fit --max-steps 10"
    ),
)
@app.command(
    "validate", cls=ExperimentCommand, help="Validate an experiment configuration."
)
@session_app.command(
    "start", cls=ExperimentCommand, help="Start a manual simulation session."
)
def experiment_command(  # noqa: PLR0913, PLR0917
    ctx: typer.Context,
    project: Annotated[
        Path, typer.Option(rich_help_panel="Runtime and emulation")
    ] = Path("."),
    infrastructure: Annotated[
        str | None, typer.Option(rich_help_panel="Common options")
    ] = None,
    infrastructure_file: Annotated[
        Path | None, typer.Option(rich_help_panel="Graphs and placement")
    ] = None,
    infrastructure_format: Annotated[
        str | None, typer.Option(rich_help_panel="Graphs and placement")
    ] = None,
    application: Annotated[
        list[str] | None,
        typer.Option(
            help="Application name or ALIAS=NAME.", rich_help_panel="Common options"
        ),
    ] = None,
    application_file: Annotated[
        list[Path] | None, typer.Option(rich_help_panel="Graphs and placement")
    ] = None,
    application_format: Annotated[
        str | None, typer.Option(rich_help_panel="Graphs and placement")
    ] = None,
    strategy: Annotated[
        str | None, typer.Option(rich_help_panel="Common options")
    ] = None,
    default_strategy: Annotated[
        str | None, typer.Option(rich_help_panel="Graphs and placement")
    ] = None,
    application_strategy: Annotated[
        list[str] | None,
        typer.Option(
            help="APP:STRATEGY or STRATEGY for one app.",
            rich_help_panel="Graphs and placement",
        ),
    ] = None,
    infrastructure_policy: Annotated[
        list[str] | None, typer.Option(rich_help_panel="Policies and workflow")
    ] = None,
    application_policy: Annotated[
        list[str] | None, typer.Option(rich_help_panel="Policies and workflow")
    ] = None,
    node_asset: Annotated[
        list[str] | None, typer.Option(rich_help_panel="Assets and paths")
    ] = None,
    edge_asset: Annotated[
        list[str] | None, typer.Option(rich_help_panel="Assets and paths")
    ] = None,
    node_assets: Annotated[
        list[Path] | None, typer.Option(rich_help_panel="Assets and paths")
    ] = None,
    edge_assets: Annotated[
        list[Path] | None, typer.Option(rich_help_panel="Assets and paths")
    ] = None,
    application_node_asset: Annotated[
        list[str] | None,
        typer.Option(
            help="Node asset for a named application.",
            rich_help_panel="Assets and paths",
        ),
    ] = None,
    application_edge_asset: Annotated[
        list[str] | None,
        typer.Option(
            help="Edge asset for a named application.",
            rich_help_panel="Assets and paths",
        ),
    ] = None,
    path_aggregator: Annotated[
        list[str] | None,
        typer.Option(help="ASSET=AGGREGATOR.", rich_help_panel="Assets and paths"),
    ] = None,
    path_algorithm: Annotated[
        str | None, typer.Option(rich_help_panel="Assets and paths")
    ] = None,
    event: Annotated[
        list[str] | None, typer.Option(rich_help_panel="Policies and workflow")
    ] = None,
    metric: Annotated[
        list[str] | None, typer.Option(rich_help_panel="Common options")
    ] = None,
    callback: Annotated[
        list[str] | None, typer.Option(rich_help_panel="Policies and workflow")
    ] = None,
    settings: Annotated[
        list[str] | None,
        typer.Option(
            "--set",
            help="COMPONENT.PARAMETER=VALUE; repeatable.",
            rich_help_panel="Common options",
        ),
    ] = None,
    seed: Annotated[
        int | None, typer.Option(rich_help_panel="Runtime and emulation")
    ] = None,
    max_steps: Annotated[
        int | None, typer.Option(min=1, rich_help_panel="Common options")
    ] = None,
    timeout: Annotated[
        float | None,
        typer.Option(
            min=0.001, callback=finite_timing, rich_help_panel="Common options"
        ),
    ] = None,
    step_every_ms: Annotated[
        float | None,
        typer.Option(
            min=0.0, callback=finite_timing, rich_help_panel="Runtime and emulation"
        ),
    ] = None,
    remote: Annotated[
        bool, typer.Option(rich_help_panel="Runtime and emulation")
    ] = False,
    remote_bootstrap: Annotated[
        str | None, typer.Option(rich_help_panel="Runtime and emulation")
    ] = None,
    ray_address: Annotated[
        str | None,
        typer.Option(
            help="Ray address, 'local' for a new cluster, or 'auto' to join.",
            rich_help_panel="Runtime and emulation",
        ),
    ] = None,
    communication: Annotated[
        str | None,
        typer.Option(
            help="Communication protocol for named applications.",
            rich_help_panel="Runtime and emulation",
        ),
    ] = None,
    run_dir: Annotated[
        Path | None, typer.Option(rich_help_panel="Runtime and emulation")
    ] = None,
    log_level: Annotated[
        str, typer.Option(rich_help_panel="Reporting and logs")
    ] = "ECLYPSE",
    log_to_file: Annotated[
        bool, typer.Option(rich_help_panel="Reporting and logs")
    ] = False,
    default_metrics: Annotated[
        bool, typer.Option(rich_help_panel="Policies and workflow")
    ] = False,
    report_format: Annotated[
        str | None, typer.Option(rich_help_panel="Reporting and logs")
    ] = None,
    reporter: Annotated[
        list[str] | None, typer.Option(rich_help_panel="Reporting and logs")
    ] = None,
    report_backend: Annotated[
        str | None, typer.Option(rich_help_panel="Reporting and logs")
    ] = None,
    report_chunk_size: Annotated[
        int, typer.Option(min=1, rich_help_panel="Reporting and logs")
    ] = 100,
    report_summary: Annotated[
        bool, typer.Option(rich_help_panel="Reporting and logs")
    ] = False,
    check_components: Annotated[
        bool, typer.Option(rich_help_panel="Runtime and emulation")
    ] = False,
):
    """Compose a simulation from named components."""
    options = dict(locals())
    del options["ctx"], options["project"]
    for key in (
        "application",
        "application_file",
        "application_strategy",
        "application_policy",
        "infrastructure_policy",
        "node_asset",
        "edge_asset",
        "node_assets",
        "edge_assets",
        "application_node_asset",
        "application_edge_asset",
        "path_aggregator",
        "event",
        "metric",
        "callback",
        "settings",
        "reporter",
    ):
        options[key] = options[key] or []
    if bool(infrastructure) == bool(infrastructure_file):
        raise UsageError("Supply exactly one infrastructure")
    if strategy and default_strategy:
        raise UsageError("Choose --strategy or --default-strategy")
    if ray_address is not None and (
        not ray_address.strip() or not (remote or remote_bootstrap)
    ):
        raise UsageError("Supply a Ray address with --remote or --remote-bootstrap")
    if communication not in {None, "mpi", "rest"} or report_format not in {
        None,
        "csv",
        "json",
        "parquet",
    }:
        raise UsageError("Invalid communication protocol or report format")
    action = ctx.info_name
    if action != "start" and (max_steps is None) == (timeout is None):
        raise UsageError("Choose exactly one limit: --max-steps or --timeout")
    project = project_path(project)
    experiment = Experiment(project, options)
    if action == "start":
        experiment.check_composition()
        result = sessions.start(project, options)
    elif action == "validate":
        experiment.check_references()
        if check_components:
            experiment.prepare()
        result = {
            "valid": True,
            "components_checked": check_components,
            "checks": "components" if check_components else "references",
        }
    else:
        result = run_experiment(experiment)
    emit(ctx, result)


@report_app.command("summary")
def report_summary(
    ctx: typer.Context,
    run_dir: Path,
    project: Path = Path("."),
    backend: Annotated[
        str | None, typer.Option(help="Backend name in the selected project.")
    ] = None,
    settings: Annotated[
        list[str] | None,
        typer.Option("--set", help="Backend parameter as NAME.KEY=VALUE."),
    ] = None,
):
    """Show run status and report summary."""
    project = project_path(project, import_local=backend is not None)
    emit(ctx, results.summary(project / run_dir, project, backend, settings or []))


@report_app.command("query")
def report_query(
    ctx: typer.Context,
    run_dir: Path,
    kind: Annotated[str, typer.Option("--type")],
    metric: list[str] | None = None,
    application: list[str] | None = None,
    service: list[str] | None = None,
    where: Annotated[
        list[str] | None,
        typer.Option(help="COLUMN=VALUE. Repeat a column to match any of its values."),
    ] = None,
    column: list[str] | None = None,
    from_event: Annotated[int, typer.Option(min=0)] = 0,
    to_event: Annotated[int, typer.Option(min=0)] = sys.maxsize,
    every: Annotated[int, typer.Option(min=1)] = 1,
    limit: Annotated[int, typer.Option(min=1)] = 100,
    offset: Annotated[int, typer.Option(min=0)] = 0,
    backend: Annotated[
        str | None, typer.Option(help="Backend name in the selected project.")
    ] = None,
    format: str | None = None,
    project: Path = Path("."),
    settings: Annotated[
        list[str] | None,
        typer.Option("--set", help="Backend parameter as NAME.KEY=VALUE."),
    ] = None,
):
    """Query a bounded page of metric rows."""
    filters = {
        k: v
        for k, v in {
            "callback_id": metric,
            "application_id": application,
            "service_id": service,
        }.items()
        if v
    }
    for expression in where or []:
        key, equals, value = expression.partition("=")
        if not key or not equals:
            raise UsageError("Expected --where COLUMN=VALUE")
        filters.setdefault(key, []).append(
            parse_value(value) if key in {"n_event", "value"} else value
        )
    project = project_path(project, import_local=backend is not None)
    emit(
        ctx,
        results.query(
            project / run_dir,
            kind,
            backend,
            format,
            filters,
            from_event,
            to_event,
            every,
            column or [],
            limit,
            offset,
            project,
            settings or [],
        ),
    )


@report_app.command("monitor")
def report_monitor(
    ctx: typer.Context,
    run_dir: Path,
    limit: Annotated[int, typer.Option(min=1)] = 100,
    offset: Annotated[int, typer.Option(min=0)] = 0,
):
    """Read service monitoring values."""
    emit(ctx, results.monitor(run_dir.resolve(), limit, offset))


@graph_app.command("convert")
def graph_convert(
    ctx: typer.Context,
    kind: str,
    source: Path,
    destination: Path,
    from_format: Annotated[
        str | None,
        typer.Option("--from", help="Source format. Defaults to suffix inference."),
    ] = None,
    to_format: Annotated[
        str | None,
        typer.Option("--to", help="Destination format. Defaults to suffix inference."),
    ] = None,
):
    """Convert a graph between IO formats."""
    from eclypse.io import load_graph

    graph_kind = _graph_kind(kind)
    if destination.exists():
        raise UsageError(f"Destination already exists: {destination}")
    graph = load_graph(source, graph_kind, using=from_format)
    _write_new_graph(graph, destination, to_format)
    emit(ctx, {"destination": str(destination.resolve())})


@graph_app.command("import")
def graph_import(
    ctx: typer.Context,
    kind: str,
    source: Path,
    format: Annotated[
        str | None,
        typer.Option("--format", help="Input format. Defaults to suffix inference."),
    ] = None,
):
    """Import a graph and inspect its identity and size."""
    from eclypse.io import load_graph

    graph = load_graph(source, _graph_kind(kind), using=format)
    emit(ctx, {"id": graph.id, "nodes": len(graph.nodes), "edges": len(graph.edges)})


@graph_app.command("export")
def graph_export(
    ctx: typer.Context,
    kind: str,
    name: str,
    destination: Path,
    format: Annotated[
        str | None,
        typer.Option("--format", help="Output format. Defaults to suffix inference."),
    ] = None,
    settings: Annotated[list[str] | None, typer.Option("--set")] = None,
    project: Path = Path("."),
):
    """Export a named graph component."""
    graph_kind = _graph_kind(kind)
    if destination.exists():
        raise UsageError(f"Destination already exists: {destination}")
    experiment = Experiment(
        project_path(project), {"settings": settings or [], "seed": None}
    )
    graph = experiment.component(graph_kind, name, target=graph_kind)
    experiment.params.finish()
    _write_new_graph(graph, destination, format)
    emit(ctx, {"destination": str(destination.resolve()), "id": graph.id})


@graph_app.command("formats")
def graph_formats(ctx: typer.Context, kind: str):
    """List registered import and export formats for a graph kind."""
    from eclypse.io import default_registry

    graph_kind = _graph_kind(kind)
    emit(
        ctx,
        {
            direction: default_registry.formats(graph_kind, direction=direction)
            for direction in ("import", "export")
        },
    )


def _graph_kind(kind: str) -> GraphKind:
    if kind not in {"application", "infrastructure"}:
        raise UsageError(f"Unknown graph kind: {kind}")
    return cast("GraphKind", kind)


def _write_new_graph(graph: AssetGraph, destination: Path, format_: str | None) -> None:
    """Reserve the destination before exporting and remove partial output on error."""
    from eclypse.io import dump_graph

    destination.touch(exist_ok=False)
    try:
        dump_graph(graph, destination, using=format_)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


@session_app.command("list")
def session_list(ctx: typer.Context, project: Path = Path(".")):
    """List local manual simulations."""
    emit(ctx, sessions.list_sessions(project.resolve()))


@session_app.command("status")
def session_status(
    ctx: typer.Context,
    session_id: Annotated[str | None, typer.Argument()] = None,
    project: Path = Path("."),
):
    """Show the session state."""
    emit(ctx, sessions.request(project, session_id, "status"))


@session_app.command("step")
def session_step(
    ctx: typer.Context,
    session_id: Annotated[str | None, typer.Argument()] = None,
    count: Annotated[int, typer.Option(min=1)] = 1,
    project: Path = Path("."),
    wait: Annotated[bool, typer.Option(help="Wait for steps to complete.")] = False,
    timeout: Annotated[
        float | None,
        typer.Option(
            min=0.001, callback=finite_timing, help="Optional wait limit in seconds."
        ),
    ] = None,
):
    """Request one or more manual steps."""
    if timeout is not None and not wait:
        raise UsageError("--timeout requires --wait")
    result = sessions.request(project, session_id, "step", count)
    if wait:
        result = sessions.wait_for_steps(project, result["session_id"], result, timeout)
    if result["request"] == "incomplete":
        message = (
            "Timed out waiting for the requested steps"
            if result.get("reason") == "timeout"
            else "Requested steps did not complete"
        )
        raise CommandError(
            result.get("message", message),
            code="step_incomplete",
            details=result,
        )
    emit(ctx, result)


@session_app.command("trigger")
def session_trigger(
    ctx: typer.Context,
    session_or_event: str,
    event_name: Annotated[str | None, typer.Argument()] = None,
    project: Path = Path("."),
):
    """Request an event with EVENT or SESSION_ID EVENT."""
    emit(
        ctx,
        sessions.request(
            project,
            session_or_event if event_name else None,
            "trigger",
            event_name or session_or_event,
        ),
    )


@session_app.command("stop")
def session_stop(
    ctx: typer.Context,
    session_id: Annotated[str | None, typer.Argument()] = None,
    project: Path = Path("."),
    timeout: Annotated[
        float | None,
        typer.Option(
            min=0.001,
            callback=finite_timing,
            help="Optional stop wait limit in seconds.",
        ),
    ] = None,
):
    """Stop the session and flush its reports."""
    session_id = sessions.resolve_id(project.resolve(), session_id)
    try:
        result = sessions.request(project, session_id, "stop", timeout=timeout)
    except TimeoutError as exc:
        raise CommandError(
            f"Timed out waiting for session {session_id} to stop. "
            f"Check 'eclypse session status {session_id}'.",
            code="stop_timeout",
            details={"session_id": session_id},
        ) from exc
    emit(ctx, result)


@app.command()
def schema(ctx: typer.Context, command: Annotated[str, typer.Argument()] = ""):
    """Describe CLI arguments and the machine response envelope."""
    from typer.main import get_command

    node = get_command(app)
    for part in command.split():
        commands = getattr(node, "commands", {})
        if part not in commands:
            raise UsageError(f"Unknown command: {part}")
        node = commands[part]
    emit(
        ctx,
        {
            "command": command,
            "commands": sorted(getattr(node, "commands", {})),
            "parameters": [
                {
                    "name": p.name,
                    "flags": [*p.opts, *p.secondary_opts]
                    if isinstance(p, TyperOption)
                    else p.opts,
                    "required": p.required,
                    "type": str(p.type_descriptor.annotation),
                    "repeatable": p.multiple,
                    "default": p.default,
                }
                for p in node.params
                if isinstance(p, (TyperArgument, TyperOption))
            ],
            "response": {
                "schema_version": 1,
                "success": ["ok", "data"],
                "failure": ["ok", "error"],
            },
        },
    )


@app.command()
def studio(
    ctx: typer.Context,
    source: Annotated[Path | None, typer.Option("--open", exists=True)] = None,
    port: Annotated[int, typer.Option(min=0, max=65535)] = 8765,
    browser: bool = True,
):
    """Open Studio locally with an optional graph, project or report directory."""
    from eclypse.studio import Studio

    def ready(url: str) -> None:
        emit(ctx, {"url": url})
        ctx.find_root().obj[1].flush()

    Studio(source).launch(port=port, open_browser=browser, on_ready=ready)


@app.command()
def init(ctx: typer.Context, directory: Annotated[Path, typer.Argument()] = Path(".")):
    """Create a small project with a custom metric."""
    path = directory / "metrics" / "node_count.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        handle.write(
            '"""Count infrastructure nodes."""\n\n'
            "from eclypse.report.metrics import infrastructure\n\n"
            "@infrastructure\ndef node_count(infra, _placement):\n"
            "    return len(infra.nodes)\n"
        )
    emit(
        ctx,
        {
            "file": str(path.resolve()),
            "example": "eclypse run --infrastructure hierarchical "
            "--set infrastructure.n=20 --application sock_shop "
            "--strategy best_fit --metric node_count --max-steps 3",
        },
    )


def _output(args: list[str]) -> tuple[list[str], str]:
    mode = "text"
    result = []
    iterator = iter(args)
    for arg in iterator:
        if arg == "--":
            result.extend([arg, *iterator])
            break
        if arg == "--output":
            mode = next(iterator, "")
        elif arg.startswith("--output="):
            mode = arg.partition("=")[2]
        else:
            result.append(arg)
    return result, mode


@contextmanager
def _diagnostics(native: bool):
    """Reserve stdout for the result, including when Ray spawns a process."""
    stdout = sys.stdout
    if not native:
        with redirect_stdout(sys.stderr):
            yield stdout
        return
    stdout.flush()
    with os.fdopen(os.dup(stdout.fileno()), "w", encoding=stdout.encoding) as output:
        try:
            os.dup2(sys.stderr.fileno(), stdout.fileno())
            with redirect_stdout(sys.stderr):
                yield output
        finally:
            stdout.flush()
            os.dup2(output.fileno(), stdout.fileno())


def _emit_error(exc: Exception | KeyboardInterrupt, mode: str, stream) -> int:
    context = exc if isinstance(exc, CommandError) else None
    cause = exc.__cause__ if context and exc.__cause__ is not None else exc
    if isinstance(cause, KeyboardInterrupt) or (
        context and context.code == "interrupted"
    ):
        status, code = INTERRUPTED, "interrupted"
    elif isinstance(cause, ImportError):
        status, code = 3, "import_error"
    elif isinstance(
        cause, (ValueError, ClickUsageError, FileNotFoundError, FileExistsError)
    ):
        status, code = 2, "invalid_input"
    else:
        status, code = 4, (context.code if context else None) or "runtime_error"

    message = str(exc) or code.replace("_", " ")
    if mode == "json":
        error: dict[str, Any] = {"code": code, "message": message}
        if context:
            error["details"] = context.details
        print(
            json.dumps({"schema_version": 1, "ok": False, "error": error}), file=stream
        )
    else:
        console = Console(stderr=True, markup=False)
        console.print(f"Error: {message}", style="red")
        if context:
            for key in ("run_dir", "session_id", "steps_requested", "steps_completed"):
                if key in context.details:
                    label = key.replace("_", " ").capitalize()
                    console.print(f"{label}: {context.details[key]}")
    return status


def main(args: list[str] | None = None) -> None:
    """Run the installed command and keep diagnostics off JSON stdout."""
    arguments, mode = _output(sys.argv[1:] if args is None else args)
    stream = sys.stdout
    previous = os.environ.get("ECLYPSE_CLI_STDERR")
    original_path = sys.path.copy()
    os.environ["ECLYPSE_CLI_STDERR"] = "1"
    try:
        if mode not in {"text", "json"}:
            raise UsageError("--output must be text or json")
        help_requested = not arguments or any(
            arg in {"--help", "--version"} for arg in arguments
        )
        with (
            nullcontext(stream)
            if help_requested
            else _diagnostics(args is None) as output
        ):
            app(
                args=arguments,
                prog_name="eclypse",
                standalone_mode=False,
                obj=(mode, output),
            )
    except (Exception, KeyboardInterrupt) as exc:
        raise SystemExit(_emit_error(exc, mode, stream)) from None
    finally:
        sys.path[:] = original_path
        if previous is None:
            os.environ.pop("ECLYPSE_CLI_STDERR", None)
        else:
            os.environ["ECLYPSE_CLI_STDERR"] = previous
