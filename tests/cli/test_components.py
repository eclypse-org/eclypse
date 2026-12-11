"""Checks for component naming and parameter binding."""

import sys

import pytest

from eclypse.cli.components import (
    ComponentResolver,
    Parameters,
    builtins,
    local_components,
    parse_value,
    resolve,
    selection,
)


def test_resolver_indexes_each_category_once(tmp_path, monkeypatch):
    from eclypse.cli import components  # noqa: PLC0415

    scans = []
    scan = components.local_components

    def counted(project, kind):
        scans.append(kind)
        return scan(project, kind)

    monkeypatch.setattr(components, "local_components", counted)
    resolver = ComponentResolver(tmp_path)
    assert resolver.resolve("strategy", "best_fit").symbol == "BestFitStrategy"
    assert resolver.resolve("strategy", "random").symbol == "RandomStrategy"
    assert scans == ["strategy"]
    (tmp_path / "strategies").mkdir()
    (tmp_path / "strategies" / "random.py").write_text("class Random: pass")
    assert ComponentResolver(tmp_path).resolve("strategy", "random").local


def test_component_index(tmp_path, monkeypatch):
    folder = tmp_path / "events"
    folder.mkdir()
    (folder / "invalid-name.py").touch()
    (folder / "broken.py").write_text("def !")
    (folder / "one.py").write_text(
        "def Meeting(): pass\ndef _helper(): pass\nMeeting.attr = 3\n"
        "__eclypse_aliases__: dict = {'calendar': 'Meeting', 'meeting': 'Meeting'}"
    )
    (folder / "two.py").write_text("def meeting(): pass\n")
    monkeypatch.syspath_prepend(str(tmp_path))

    names = [component.name for component, _ in local_components(tmp_path, "event")]
    assert "broken" in names
    assert "invalid-name" not in names
    assert resolve(tmp_path, "event", "calendar").load().__name__ == "Meeting"
    try:
        with pytest.raises(ValueError, match="Ambiguous"):
            resolve(tmp_path, "event", "meeting")
        with pytest.raises(ValueError, match="No symbol"):
            resolve(tmp_path, "event", "two")
        with pytest.raises(SyntaxError):
            resolve(tmp_path, "event", "broken").load()
        (folder / "invalid_alias.py").write_text("__eclypse_aliases__ = ['wrong']")
        with pytest.raises(ValueError, match="Invalid __eclypse_aliases__"):
            local_components(tmp_path, "event")
    finally:
        sys.modules.pop("events.one", None)


def test_parameter_types_and_binding():
    def custom(name: str, levels: list, seed: int):
        return name, levels, seed

    params = Parameters.parse(["demo.seed=12", "demo.name=012", "demo.levels=[1,2]"])
    values = params.take("demo", custom, {"seed": 1})
    assert custom(**values) == ("012", [1, 2], 12)
    params.finish()
    with pytest.raises(ValueError, match="Ambiguous"):
        params.take("demo", custom, {})
    with pytest.raises(ValueError, match="in one place"):
        Parameters.parse(["demo.seed=4", "demo.name=local"]).take(
            "demo", custom, {"name": "other"}
        )
    with pytest.raises(ValueError, match="Invalid JSON"):
        parse_value("[1,")
    assert selection("alpha=energy") == ("alpha", "energy")
    with pytest.raises(ValueError, match="Invalid component selection"):
        selection("a-b=energy")
    assert "default" in builtins("bootstrap")
    assert "polars_lazy" in builtins("backend")
    assert "degrade.reduce" in builtins("policy")
    assert "start" in builtins("event")
