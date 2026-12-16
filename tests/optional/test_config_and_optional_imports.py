from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from eclypse.simulation.config import (
    SimulationConfig,
    _require_module,
)
from eclypse.utils.defaults import (
    PARQUET_REPORT_DIR,
    TENSORBOARD_REPORT_DIR,
)
from eclypse.workflow.event import (
    EclypseEvent,
    EventRole,
)


def _require_installed(module_name: str):
    if importlib.util.find_spec(module_name) is None:
        pytest.skip(f"Optional dependency {module_name!r} is not installed.")


@pytest.mark.optional
def test_studio_exports_installed_viewer():
    _require_installed("eclypse_studio")
    viewer = importlib.import_module("eclypse.studio").Studio
    assert viewer is importlib.import_module("eclypse_studio").Studio


class ExtraMetricEvent(EclypseEvent):
    def __init__(self, name: str, report: str):
        super().__init__(
            name=name,
            event_type="simulation",
            role=EventRole.METRIC,
            report=report,
        )

    def __call__(self, *_args, **_kwargs):
        return {"value": 1}


@pytest.mark.optional
@pytest.mark.parametrize("dependency", ["pandas", "polars", "ray", "tensorboardX"])
def test_config_import_targets_are_available_for_installed_optional_dependencies(
    dependency,
):
    _require_installed(dependency)
    _require_module(dependency)


@pytest.mark.optional
@pytest.mark.parametrize("backend", ["pandas", "polars", "polars_lazy"])
def test_simulation_config_accepts_optional_backend_dependencies(
    tmp_path: Path, backend
):
    _require_installed("pandas" if backend == "pandas" else "polars")
    config = SimulationConfig(path=tmp_path / backend, report_backend=backend)
    assert config.report_backend == backend


@pytest.mark.optional
def test_simulation_config_resolves_optional_reporters_and_remote(tmp_path: Path):
    _require_installed("ray")
    _require_installed("polars")
    _require_installed("tensorboardX")

    config = SimulationConfig(
        path=tmp_path / "optional-reporters",
        report_backend="pandas",
        remote=True,
        events=[
            ExtraMetricEvent("tensorboard_metric", TENSORBOARD_REPORT_DIR),
            ExtraMetricEvent("parquet_metric", PARQUET_REPORT_DIR),
        ],
    )

    assert config.remote is not None
    assert config.reporters is not None
    assert TENSORBOARD_REPORT_DIR in config.reporters
    assert PARQUET_REPORT_DIR in config.reporters
