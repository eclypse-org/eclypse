"""Discover project components without importing them until selected."""

from __future__ import annotations

import ast
import inspect
import json
import re
import runpy
from collections import defaultdict
from contextlib import suppress
from dataclasses import (
    dataclass,
    field,
)
from importlib import import_module
from typing import (
    TYPE_CHECKING,
    Any,
    get_type_hints,
)

if TYPE_CHECKING:
    from pathlib import Path

FOLDERS = {
    "infrastructure": "infrastructures",
    "application": "applications",
    "strategy": "strategies",
    "policy": "policies",
    "event": "events",
    "metric": "metrics",
    "callback": "callbacks",
    "asset": "assets",
    "aggregator": "aggregators",
    "algorithm": "algorithms",
    "reporter": "reporters",
    "backend": "backends",
    "bootstrap": "bootstraps",
}
MODULES = {
    "infrastructure": "eclypse.builders.infrastructure",
    "application": "eclypse.builders.application",
    "strategy": "eclypse.placement.strategies",
    "asset": "eclypse.graph.assets.defaults",
    "event": "eclypse.workflow.event.defaults",
    "metric": "eclypse.report.metrics.defaults",
    "reporter": "eclypse.report.reporters",
    "backend": "eclypse.report.backends",
    "bootstrap": "eclypse.remote.bootstrap",
}


def normal(name: str) -> str:
    """Normalise a name without changing qualified-name separators."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).replace("-", "_").lower()


@dataclass(frozen=True)
class Component:
    """A discoverable name and its Python source."""

    name: str
    symbol: str
    source: str
    local: bool = False

    def load(self) -> Any:
        """Load only the selected source."""
        return getattr(import_module(self.source), self.symbol)


def local_components(project: Path, kind: str) -> list[tuple[Component, Path]]:
    """Index module names, top-level symbols and explicit literal aliases."""
    folder = FOLDERS[kind]
    found = []
    for path in sorted((project / folder).glob("*.py")):
        if path.stem.startswith("_") or not path.stem.isidentifier():
            continue
        module = f"{folder}.{path.stem}"
        source = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source, filename=str(path))
        except SyntaxError:
            found.append((Component(normal(path.stem), path.stem, module, True), path))
            continue
        symbols, aliases = _symbols(tree, path)
        for name in sorted(symbols - {"__eclypse_aliases__"}):
            if name.startswith("_"):
                continue
            found.append((Component(normal(name), name, module, True), path))
        for alias, symbol in aliases.items():
            if normal(alias) != normal(symbol):
                found.append((Component(normal(alias), symbol, module, True), path))
        if not any(
            normal(symbol) == normal(path.stem) for symbol in symbols | aliases.keys()
        ):
            found.append((Component(normal(path.stem), "", module, True), path))
    return found


def _symbols(tree: ast.Module, path: Path) -> tuple[set[str], dict[str, str]]:
    symbols = set()
    aliases: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            symbols.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if not isinstance(target, ast.Name):
                    continue
                if target.id == "__eclypse_aliases__":
                    declared = (
                        ast.literal_eval(node.value) if node.value is not None else None
                    )
                    if not isinstance(declared, dict) or not all(
                        isinstance(k, str) and isinstance(v, str)
                        for k, v in declared.items()
                    ):
                        raise ValueError(f"Invalid __eclypse_aliases__ in {path}")
                    aliases = declared
                else:
                    symbols.add(target.id)
    return symbols, aliases


def _module_components(kind: str, module: str) -> dict[str, Component]:
    obj = import_module(module)
    suffix = {
        "strategy": "Strategy",
        "event": "Event",
        "reporter": "Reporter",
        "backend": "Backend",
        "bootstrap": "Bootstrap",
    }.get(kind)
    names = getattr(obj, "__all__", vars(obj))
    result = {}
    for symbol in names:
        if suffix:
            if not symbol.endswith(suffix):
                continue
            symbol_name = (
                "default"
                if symbol == "RemoteBootstrap"
                else symbol.removesuffix(suffix)
            )
        elif kind in {"application", "infrastructure"}:
            if not symbol.startswith("get_"):
                continue
            symbol_name = symbol.removeprefix("get_")
        else:
            symbol_name = symbol
        if symbol in {"PlacementStrategy", "Reporter", "FrameBackend", "EclypseEvent"}:
            continue
        name = normal(symbol_name)
        result[name] = Component(name, symbol, module)
    return result


def builtins(kind: str) -> dict[str, Component]:
    """Expose framework built-ins via their public names."""
    if kind == "policy":
        root = "eclypse.policies"
        policy_groups = (
            "compose",
            "constraints",
            "degrade",
            "distribution",
            "failure",
            "noise",
            "replay",
            "schedule",
            "topology",
            "workload",
        )
        return {
            f"{group}.{name}": component
            for group in policy_groups
            for name, component in _module_components(kind, f"{root}.{group}").items()
        }
    if kind == "asset":
        return {
            name: Component(name, name, MODULES[kind])
            for name in (
                "cpu",
                "ram",
                "storage",
                "gpu",
                "availability",
                "processing_time",
                "latency",
                "bandwidth",
            )
        }
    if kind not in MODULES:
        return {}
    components = _module_components(kind, MODULES[kind])
    if kind == "application":
        components.update(_module_components(kind, "eclypse.builders.workflow"))
    return components


def resolve(project: Path, kind: str, name: str) -> Component:
    """Resolve local names first, reporting ambiguous and broken definitions."""
    return ComponentResolver(project).resolve(kind, name)


class ComponentResolver:
    """Index each component category once per experiment."""

    def __init__(self, project: Path):
        """Start with empty indexes for this project."""
        self.project = project
        self._local: dict[str, dict[str, list[tuple[Component, Path]]]] = {}
        self._builtins: dict[str, dict[str, Component]] = {}

    def resolve(self, kind: str, name: str) -> Component:
        """Resolve a name with local precedence and explicit ambiguity errors."""
        key = normal(name)
        entries = self._local_index(kind).get(key, [])
        choices = self._candidates(entries, key)
        if len(choices) > 1:
            raise ValueError(
                f"Ambiguous {kind} '{name}': {', '.join(str(p) for _, p in choices)}"
            )
        if choices:
            return choices[0][0]
        if component := self._builtin_index(kind).get(key):
            return component
        if entries:
            raise ValueError(
                f"No symbol '{name}' in {entries[0][1]}; use a symbol name or an alias"
            )
        raise ValueError(
            f"{kind.capitalize()} '{name}' not found. Run 'eclypse list {kind}'."
        )

    def catalog(self, kind: str) -> list[dict[str, Any]]:
        """List indexed components and whether a local candidate takes precedence."""
        local = self._local_index(kind)
        choices = {
            name: self._candidates(entries, name) for name, entries in local.items()
        }
        rows = [
            {
                "kind": kind,
                "name": name,
                "origin": "builtin",
                "source": component.source,
                "shadowed": bool(choices.get(name)),
            }
            for name, component in sorted(self._builtin_index(kind).items())
        ]
        rows.extend(
            {
                "kind": kind,
                "name": name,
                "origin": "local",
                "source": str(path),
                "shadowed": (component, path) not in choices[name],
            }
            for name, entries in local.items()
            for component, path in entries
            if component.symbol
        )
        return rows

    def _local_index(self, kind: str) -> dict[str, list[tuple[Component, Path]]]:
        if kind not in self._local:
            index = defaultdict(list)
            for item, path in local_components(self.project, kind):
                index[item.name].append((item, path))
            self._local[kind] = index
        return self._local[kind]

    def _builtin_index(self, kind: str) -> dict[str, Component]:
        if kind not in self._builtins:
            self._builtins[kind] = builtins(kind)
        return self._builtins[kind]

    @staticmethod
    def _candidates(
        entries: list[tuple[Component, Path]], name: str
    ) -> list[tuple[Component, Path]]:
        candidates = [entry for entry in entries if entry[0].symbol]
        exact = [entry for entry in candidates if normal(entry[1].stem) == name]
        return exact or candidates


def bulk_assets(path: Path, key: str) -> dict[str, Any]:
    """Read an explicit Python file exporting a dictionary of assets."""
    from eclypse.graph.assets import Asset

    values = runpy.run_path(str(path)).get(key)
    if not isinstance(values, dict) or not all(
        isinstance(name, str) and isinstance(asset, Asset)
        for name, asset in values.items()
    ):
        raise ValueError(f"{path} must export {key}: dict[str, Asset]")
    return values


def parse_value(value: str) -> Any:
    """Accept plain text and JSON scalars, lists and objects."""
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        if value.startswith(("[", "{", '"')):
            raise ValueError(f"Invalid JSON parameter value: {value}") from None
        return value


@dataclass
class Parameters:
    """Bind repeatable --set values to selected components."""

    overrides: dict[str, dict[str, str]]
    targets: set[str] = field(default_factory=set)

    @classmethod
    def parse(cls, entries: list[str]) -> Parameters:
        """Read order-independent target.parameter=value assignments."""
        result: dict[str, dict[str, str]] = {}
        for entry in entries:
            key, equals, value = entry.partition("=")
            target, dot, parameter = key.rpartition(".")
            if not equals or not dot or not target or not parameter.isidentifier():
                raise ValueError(
                    f"Invalid --set '{entry}'; expected component.parameter=value"
                )
            group = result.setdefault(normal(target), {})
            if parameter in group:
                raise ValueError(f"Duplicate --set '{key}'")
            group[parameter] = value
        return cls(result)

    def take(
        self,
        alias: str,
        target: Any,
        injected: dict[str, Any],
        *,
        signature: inspect.Signature | None = None,
    ) -> dict[str, Any]:
        """Resolve a component signature, defaults and explicit overrides."""
        alias = normal(alias)
        raw = self.overrides.get(alias, {})
        if raw and alias in self.targets:
            raise ValueError(
                f"Ambiguous --set target '{alias}'; give components unique aliases"
            )
        self.targets.add(alias)
        if signature is None:
            signature = inspect.signature(target)
        hints = {}
        if raw:
            # Some public signatures use TYPE_CHECKING-only imports.
            with suppress(NameError, TypeError):
                hints = get_type_hints(
                    target.__init__ if inspect.isclass(target) else target
                )
        result = {
            k: (
                v
                if hints.get(k) is str
                or (
                    k in signature.parameters
                    and signature.parameters[k].annotation in (str, "str")
                )
                else parse_value(v)
            )
            for k, v in raw.items()
        }
        for key, value in injected.items():
            if key in result and key != "seed":
                raise ValueError(f"Specify '{alias}.{key}' in one place")
            result.setdefault(key, value)
        try:
            signature.bind(**result)
        except TypeError as exc:
            raise ValueError(f"{alias}: {exc}") from exc
        return result

    def finish(self) -> None:
        """Reject overrides that could not bind to a component."""
        self.check_targets(self.targets)

    def check_targets(self, targets: set[str]) -> None:
        """Reject overrides with an unknown target."""
        unused = self.overrides.keys() - targets
        if unused:
            raise ValueError(f"Unknown --set target(s): {', '.join(sorted(unused))}")


def selection(value: str) -> tuple[str, str]:
    """Parse an optional alias=name prefix."""
    alias, equals, name = value.partition("=")
    if equals and (not alias.isidentifier() or not name):
        raise ValueError(f"Invalid component selection: {value}")
    return (alias, name) if equals else (normal(value), value)
