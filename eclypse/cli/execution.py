"""Compose and execute simulations from CLI selections."""

from __future__ import annotations

import inspect
import signal
from contextlib import suppress
from copy import deepcopy
from functools import cached_property
from random import SystemRandom
from typing import (
    TYPE_CHECKING,
    Any,
    cast,
)
from uuid import uuid4

from eclypse import __version__
from eclypse.cli.components import (
    ComponentResolver,
    Parameters,
    bulk_assets,
    normal,
    selection,
)
from eclypse.cli.errors import CommandError
from eclypse.cli.results import write_manifest

if TYPE_CHECKING:
    from pathlib import Path

    from eclypse.graph import (
        Application,
        Infrastructure,
    )
    from eclypse.simulation import SimulationConfig

_APPLICATION_COMPONENTS = {
    "application_strategy": "strategy",
    "application_policy": "policy",
    "application_node_asset": "asset",
    "application_edge_asset": "asset",
}
_STRATEGY_REQUIRED = (
    "Supply --strategy or an --application-strategy for every application"
)
_APPLICATION_ASSETS = ("application_node_asset", "application_edge_asset")
_IMPORTED_APPLICATION_ASSETS = "Application asset options require a named --application"


class Experiment:
    """Resolve choices and assemble one simulation."""

    def __init__(self, project: Path, options: dict[str, Any]):
        """Store run options and resolve the shared seed."""
        self.project = project
        self.resolver = ComponentResolver(project)
        self.options = options
        self.params = Parameters.parse(options["settings"])
        self.seed = (
            options["seed"]
            if options["seed"] is not None
            else SystemRandom().randrange(10**9)
        )
        self.components: list[dict[str, Any]] = []

    def check_references(self) -> None:
        """Check selected names and file paths without loading local code."""
        self.check_composition()
        options = self.options
        targets = set()
        kinds = {
            **{
                name: name
                for name in (
                    "infrastructure",
                    "application",
                    "strategy",
                    "event",
                    "metric",
                    "callback",
                )
            },
            "default_strategy": "strategy",
            "infrastructure_policy": "policy",
            "node_asset": "asset",
            "edge_asset": "asset",
            "path_algorithm": "algorithm",
            "report_backend": "backend",
            "remote_bootstrap": "bootstrap",
        }
        for key, kind in kinds.items():
            values = options[key] or ()
            for value in (values,) if isinstance(values, str) else values:
                alias, name = selection(value)
                self.resolve_component(kind, name)
                if kind != "algorithm":
                    targets.add(normal(self.parameter_target(kind, alias)))
        for config in self.application_components.values():
            for field, references in config.items():
                kind = _APPLICATION_COMPONENTS[field]
                for reference in references:
                    alias, name = selection(reference)
                    self.resolve_component(kind, name)
                    targets.add(normal(self.parameter_target(kind, alias)))
        for reference in self.path_aggregators.values():
            _, name = selection(reference)
            self.resolver.resolve("aggregator", name)
        for reference in self.reporter_components.values():
            _, name = selection(reference)
            self.resolver.resolve("reporter", name)
        self._check_input_files()
        self.params.check_targets(targets)

    def _check_input_files(self) -> None:
        options = self.options
        paths = (
            options["infrastructure_file"],
            *options["application_file"],
            *options["node_assets"],
            *options["edge_assets"],
        )
        for path in filter(None, paths):
            if not (self.project / path).is_file():
                raise FileNotFoundError(self.project / path)

    def check_placement(self) -> None:
        """Reject missing strategies when this follows from the CLI arguments."""
        opts = self.options
        scoped = self.application_components
        if opts["strategy"] or opts["default_strategy"]:
            return
        app_count = len(opts["application"]) + len(opts["application_file"])
        if (
            sum(bool(config.get("application_strategy")) for config in scoped.values())
            < app_count
        ):
            raise ValueError(_STRATEGY_REQUIRED)

    def check_composition(self) -> None:
        """Reject incompatible options before loading graphs or custom code."""
        opts = self.options
        if not opts["application"]:
            if any(opts[field] for field in _APPLICATION_ASSETS):
                raise ValueError(_IMPORTED_APPLICATION_ASSETS)
            if opts["communication"]:
                raise ValueError("--communication requires a named --application")
        for kind in ("application", "infrastructure"):
            if opts[f"{kind}_format"] and not opts[f"{kind}_file"]:
                raise ValueError(f"--{kind}-format requires --{kind}-file")
        if opts["infrastructure_file"] and any(
            opts[field]
            for field in (
                "node_asset",
                "edge_asset",
                "node_assets",
                "edge_assets",
                "path_algorithm",
            )
        ):
            raise ValueError("Graph constructor options require --infrastructure")
        self.check_placement()

    @cached_property
    def path_aggregators(self) -> dict[str, str]:
        """Parse asset-to-aggregator assignments for validation and execution."""
        assignments = {}
        for value in self.options["path_aggregator"]:
            key, equals, reference = value.partition("=")
            if not key or not equals or not reference or key in assignments:
                raise ValueError("Expected unique --path-aggregator ASSET=NAME")
            assignments[key] = reference
        return assignments

    @cached_property
    def reporter_components(self) -> dict[str, str]:
        """Index reporter selectors by their unique output names."""
        reporters = {}
        for reference in self.options["reporter"]:
            alias, _ = selection(reference)
            if alias in reporters:
                raise ValueError(f"Duplicate reporter: {alias}")
            reporters[alias] = reference
        return reporters

    @cached_property
    def application_components(self) -> dict[str, dict[str, list[str]]]:
        """Parse application-scoped options independently of graph construction."""
        opts = self.options
        aliases = {selection(value)[0] for value in opts["application"]}
        if len(aliases) != len(opts["application"]):
            raise ValueError("Application aliases must be unique")
        count = len(opts["application"]) + len(opts["application_file"])
        scoped: dict[str, dict[str, list[str]]] = {}
        for field in _APPLICATION_COMPONENTS:
            for value in opts[field]:
                target, colon, reference = value.partition(":")
                if colon:
                    if not target:
                        raise ValueError(f"Unknown application target: {target}")
                else:
                    if count != 1:
                        raise ValueError(
                            f"--{field.replace('_', '-')} needs APP:NAME "
                            "with multiple applications"
                        )
                    reference = target
                    target = ""
                references = scoped.setdefault(target, {}).setdefault(field, [])
                if field == "application_strategy" and references:
                    raise ValueError(
                        f"More than one strategy for {target or 'the application'}"
                    )
                references.append(reference)
        return scoped

    def parameter_target(self, kind: str, alias: str) -> str:
        """Return the same parameter target used for validation and construction."""
        if kind == "infrastructure":
            return "infrastructure"
        if (
            kind == "application"
            and len(self.options["application"]) == 1
            and normal(alias) not in self.params.overrides
        ):
            return "application"
        return alias

    def resolve_component(self, kind: str, name: str):
        """Reject built-in composition that requires Python policy objects."""
        item = self.resolver.resolve(kind, name)
        if item.source == "eclypse.policies.compose" and item.symbol == "chain":
            raise ValueError(
                "compose.chain requires policy callables. "
                "Define the composed policy in policies/ and select it by name."
            )
        return item

    def component(  # noqa: C901
        self,
        kind: str,
        reference: str,
        *,
        target: str | None = None,
        injected: dict[str, Any] | None = None,
        direct: bool = False,
    ) -> Any:
        """Load a selected component and call its constructor if needed."""
        alias, name = selection(reference)
        item = self.resolve_component(kind, name)
        obj = item.load()
        from eclypse.graph import (
            Application,
            Infrastructure,
        )
        from eclypse.graph.assets import Asset
        from eclypse.placement.strategies import PlacementStrategy
        from eclypse.remote.bootstrap import RemoteBootstrap
        from eclypse.report import FrameBackend
        from eclypse.report.reporter import Reporter
        from eclypse.workflow.event import (
            EclypseEvent,
            EventRole,
        )

        expected = {
            "asset": Asset,
            "application": Application,
            "infrastructure": Infrastructure,
            "strategy": PlacementStrategy,
            "bootstrap": RemoteBootstrap,
            "backend": FrameBackend,
            "event": EclypseEvent,
            "metric": EclypseEvent,
            "callback": EclypseEvent,
        }.get(kind)
        params = {}
        kwargs = dict(injected or {})
        aggregators = (
            kwargs.pop("path_assets_aggregators", None)
            if kind == "infrastructure"
            else None
        )
        key = target or self.parameter_target(kind, alias)
        if kind == "reporter":
            if not inspect.isclass(obj) or not issubclass(obj, Reporter):
                raise ValueError(f"{name} must be a Reporter class")
        elif direct or (expected is not None and isinstance(obj, expected)):
            if not callable(obj) and direct:
                raise ValueError(f"{name} must be callable")
            if self.params.overrides.get(key) or kwargs:
                raise ValueError(
                    f"{name} is already configured and does not accept these options"
                )
        else:
            if not callable(obj):
                raise ValueError(f"{name} must be callable")
            signature = inspect.signature(obj)
            if (
                "link_assets" in signature.parameters
                and "edge_assets" in kwargs
                and kind == "infrastructure"
            ):
                kwargs["link_assets"] = kwargs.pop("edge_assets")
            if aggregators and "path_assets_aggregators" in signature.parameters:
                kwargs["path_assets_aggregators"] = aggregators
            if "seed" in signature.parameters:
                kwargs.setdefault("seed", self.seed)
            params = self.params.take(key, obj, kwargs, signature=signature)
            obj = obj(**params)
        if expected is not None and not isinstance(obj, expected):
            raise ValueError(f"{name} must produce {expected.__name__}")
        if kind == "policy" and not callable(obj):
            raise ValueError(f"{name} must return a policy callable")
        if kind in {"event", "metric", "callback"} and obj.role != EventRole(kind):
            raise ValueError(f"{name} has role '{obj.role}', expected '{kind}'")
        if isinstance(obj, EclypseEvent):
            # Config mutates report formats and the simulator mutates trigger state.
            obj = deepcopy(obj)
        self.components.append(
            {
                "kind": kind,
                "selector": name,
                "alias": key,
                "origin": "local" if item.local else "builtin",
                "module": item.source,
                "symbol": item.symbol,
                "identity": getattr(obj, "id", getattr(obj, "name", name)),
                "parameters": {
                    k: v for k, v in params.items() if k not in kwargs or k == "seed"
                },
            }
        )
        return obj

    def assets(
        self, references: list[str], files: list[Path], scope: str
    ) -> dict[str, Any]:
        """Combine assets selected by name and explicit files."""
        assets: dict[str, Any] = {}
        for path in files:
            group = bulk_assets(self.project / path, f"{scope}_assets")
            if overlap := assets.keys() & group.keys():
                raise ValueError(
                    f"Duplicate {scope} assets: {', '.join(sorted(overlap))}"
                )
            assets.update(group)
        for reference in references:
            alias, _ = selection(reference)
            if alias in assets:
                raise ValueError(f"Duplicate {scope} assets: {alias}")
            assets[alias] = self.component("asset", reference)
        return assets

    def infrastructure(self):
        """Build infrastructure and attach CLI-selected graph components."""
        opts = self.options
        injected = {}
        for scope in ("node", "edge"):
            assets = self.assets(opts[f"{scope}_asset"], opts[f"{scope}_assets"], scope)
            if assets:
                injected[f"{scope}_assets"] = assets
        if opts["path_algorithm"]:
            injected["path_algorithm"] = self.component(
                "algorithm", opts["path_algorithm"], direct=True
            )
        aggregators = {
            key: self.component("aggregator", reference, direct=True)
            for key, reference in self.path_aggregators.items()
        }
        if opts["infrastructure_file"]:
            graph = self._import_infrastructure(aggregators)
        else:
            graph = self.component(
                "infrastructure",
                opts["infrastructure"],
                injected={**injected, "path_assets_aggregators": aggregators},
            )
        graph.path_assets_aggregators.update(aggregators)
        self._add_policies(graph, opts["infrastructure_policy"])
        return graph

    def _import_infrastructure(self, aggregators: dict[str, Any]) -> Infrastructure:
        from eclypse.io import (
            InfrastructureContext,
            TOSCAInfrastructureContext,
            load_infrastructure,
        )
        from eclypse.io._helpers import infer_format

        source = self.project / self.options["infrastructure_file"]
        format_ = self.options["infrastructure_format"] or infer_format(source)
        registered: dict[str, Any] = {}
        for asset, reference in self.path_aggregators.items():
            alias, name = selection(reference)
            aggregator = aggregators[asset]
            for key in (asset, alias, name):
                if registered.setdefault(key, aggregator) is not aggregator:
                    raise ValueError(f"Ambiguous path aggregator name: {key}")
        context_type = (
            TOSCAInfrastructureContext if format_ == "tosca" else InfrastructureContext
        )
        return load_infrastructure(
            source,
            format_,
            infrastructure_context=context_type(path_assets_aggregators=registered),
        )

    def applications(self):
        """Construct applications, their policies and placement strategies."""
        opts = self.options
        applications = []
        scoped = self.application_components
        for value in opts["application"]:
            alias, _ = selection(value)
            kwargs = {}
            if opts["communication"]:
                kwargs["communication_interface"] = opts["communication"]
            for scope in ("node", "edge"):
                field = f"application_{scope}_asset"
                references = [
                    *scoped.get("", {}).get(field, []),
                    *scoped.get(alias, {}).get(field, []),
                ]
                assets = self.assets(references, [], scope)
                if assets:
                    kwargs[f"{scope}_assets"] = assets
            app = self.component("application", value, injected=kwargs)
            applications.append((alias, app))
        for path in opts["application_file"]:
            from eclypse.io import load_application

            app = load_application(self.project / path, opts["application_format"])
            applications.append((None, app))
        return self._configure_applications(applications)

    def _configure_applications(
        self, applications: list[tuple[str | None, Application]]
    ):
        ids = [app.id for _, app in applications]
        if len(set(ids)) != len(ids):
            raise ValueError("Application IDs must be unique")
        configs: list[dict[str, list[str]]] = [{} for _ in applications]
        for target, options in self.application_components.items():
            matches = [
                index
                for index, (alias, app) in enumerate(applications)
                if not target or target in (alias, app.id)
            ]
            if not matches:
                raise ValueError(f"Unknown application target: {target}")
            if len(matches) > 1:
                raise ValueError(f"Ambiguous application target: {target}")
            index = matches[0]
            alias, app = applications[index]
            if any(options.get(field) for field in _APPLICATION_ASSETS):
                if alias is None:
                    raise ValueError(f"{app.id}: {_IMPORTED_APPLICATION_ASSETS}")
                if target and target != alias:
                    raise ValueError(
                        f"Use application alias '{alias}' for constructor asset options"
                    )
            for field, references in options.items():
                configs[index].setdefault(field, []).extend(references)
        return [
            self.configure_application(app, config)
            for (_, app), config in zip(applications, configs, strict=True)
        ]

    def configure_application(self, app, config):
        """Apply graph-specific policies and select a placement strategy."""
        self._add_policies(app, config.get("application_policy", []))
        strategies = config.get("application_strategy", [])
        if len(strategies) > 1:
            raise ValueError(f"More than one strategy for {app.id}")
        return app, self.component("strategy", strategies[0]) if strategies else None

    def _add_policies(self, graph, references: list[str]) -> None:
        graph.update_policies = [
            *graph.update_policies,
            *(self.component("policy", ref) for ref in references),
        ]

    def prepare(self, *, manual: bool = False):
        """Prepare graphs and configuration without starting the simulator."""
        from eclypse.simulation import SimulationConfig

        self.check_composition()
        opts = self.options
        infra = self.infrastructure()
        apps = self.applications()
        remote = (
            self.component("bootstrap", opts["remote_bootstrap"])
            if opts["remote_bootstrap"]
            else opts["remote"]
        )
        if opts["ray_address"] is not None:
            from eclypse.remote.bootstrap import RemoteBootstrap

            if not isinstance(remote, RemoteBootstrap):
                remote = RemoteBootstrap(ray_address=opts["ray_address"])
            else:
                remote.ray_address = opts["ray_address"]
        events = [
            self.component(kind, ref)
            for kind in ("event", "metric", "callback")
            for ref in opts[kind]
        ]
        if not remote and any(event.remote for event in events):
            raise ValueError("Remote events or metrics require --remote")
        if remote and any(not app.has_service_implementations for app, _ in apps):
            raise ValueError(
                "Remote execution requires service implementations "
                "(try --communication mpi)"
            )
        reporters = {
            alias: self.component("reporter", reference)
            for alias, reference in self.reporter_components.items()
        }
        backend = (
            self.component("backend", opts["report_backend"])
            if opts["report_backend"]
            else None
        )
        chosen = opts["strategy"] or opts["default_strategy"]
        strategy = self.component("strategy", chosen) if chosen else None
        self.params.finish()
        path = (
            self.project / opts["run_dir"]
            if opts["run_dir"]
            else self.project / "runs" / uuid4().hex
        )
        if path.exists():
            raise ValueError(f"Run directory already exists: {path}")
        cadence = opts["step_every_ms"]
        if cadence is None:
            cadence = "manual" if manual else (100.0 if remote else "auto")
        config = SimulationConfig(
            events=events,
            seed=self.seed,
            path=path,
            remote=remote,
            step_every_ms=cadence,
            max_steps=opts["max_steps"],
            timeout=opts["timeout"],
            default_strategy=strategy,
            include_default_metrics=opts["default_metrics"],
            reporters=reporters,
            report_backend=backend,
            report_format=opts["report_format"],
            report_chunk_size=opts["report_chunk_size"],
            log_level=opts["log_level"],
            log_to_file=opts["log_to_file"],
            strict_runtime=True,
        )
        if config.path != path:
            raise FileExistsError(f"Run directory already exists: {path}")
        return infra, apps, config


def run_metadata(
    experiment: Experiment,
    infra: Infrastructure,
    apps: list[Application],
    config: SimulationConfig,
) -> dict[str, Any]:
    """Describe a run irrespective of how its simulator is controlled."""
    path = cast("Path", config.path)
    return {
        "status": "running",
        "mode": "emulation" if config.remote else "simulation",
        "seed": config.seed,
        "infrastructure_id": infra.id,
        "application_ids": [app.id for app in apps],
        "run_dir": str(path),
        "framework_version": __version__,
        "project": str(experiment.project),
        "components": experiment.components,
    }


def run_experiment(experiment: Experiment) -> dict[str, Any]:
    """Run to completion, saving a manifest for full or partial results."""
    from eclypse.simulation import Simulation

    infra, apps, config = experiment.prepare()
    path = cast("Path", config.path)
    path.mkdir(parents=True, exist_ok=False)
    result = run_metadata(experiment, infra, [app for app, _ in apps], config)
    interrupted = False
    simulation = None
    details = {"run_dir": str(path), "manifest": str(path / "manifest.json")}

    def interrupt(_signum, _frame):
        nonlocal interrupted
        interrupted = True
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGINT, interrupt)
    try:
        result["config"] = config.to_dict()
        simulation = Simulation(infra, config)
        for app, strategy in apps:
            simulation.register(app, strategy)
        simulation.run()
        if interrupted:
            raise KeyboardInterrupt
        result["status"] = "completed"
        if experiment.options["report_summary"]:
            try:
                result["summary"] = simulation.report.describe()
            except FileNotFoundError:
                result["summary"] = None
    except (Exception, KeyboardInterrupt) as exc:
        interrupted = interrupted or isinstance(exc, KeyboardInterrupt)
        result["status"] = "interrupted" if interrupted else "failed"
        if str(exc):
            result["message"] = str(exc)
        if simulation is not None:
            with suppress(Exception):
                simulation.stop()
        raise CommandError(
            str(exc) or ("Run interrupted" if interrupted else type(exc).__name__),
            details=details,
            code="interrupted" if interrupted else None,
        ) from exc
    finally:
        signal.signal(signal.SIGINT, previous)
        write_manifest(path, result)
    return result
