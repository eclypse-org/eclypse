from __future__ import annotations

import importlib.util
import textwrap
from pathlib import Path
from types import SimpleNamespace
from typing import (
    TYPE_CHECKING,
    cast,
)

import pytest

from eclypse.report.reporters import (
    ParquetReporter,
    TensorBoardReporter,
)
from eclypse.utils.defaults import PARQUET_REPORT_DIR

if TYPE_CHECKING:
    from eclypse.workflow.event.event import EclypseEvent


def _require_installed(module_name: str):
    if importlib.util.find_spec(module_name) is None:
        pytest.skip(f"Optional dependency {module_name!r} is not installed.")


@pytest.mark.optional
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reporter_class", "dependency"),
    [(ParquetReporter, "polars"), (TensorBoardReporter, "tensorboardX")],
)
async def test_optional_reporters_initialise_with_real_dependencies(
    tmp_path: Path, reporter_class, dependency
):
    _require_installed(dependency)
    reporter = reporter_class(tmp_path)
    await reporter.init()
    callback = cast(
        "EclypseEvent",
        SimpleNamespace(
            is_metric=True,
            data=(("shop", "gateway", 3.0),),
            type="service",
            name="latency",
        ),
    )
    rows = list(reporter.report("step", 1, callback))
    await reporter.write("service", rows)
    if reporter_class is ParquetReporter:
        import polars as pl  # noqa: PLC0415

        path = tmp_path / PARQUET_REPORT_DIR / "service" / "part-000000.parquet"
        assert reporter.report_path == tmp_path / PARQUET_REPORT_DIR
        assert pl.read_parquet(path)["value"].to_list() == [3.0]
    else:
        assert reporter.writer is not None
    await reporter.close()


@pytest.mark.optional
@pytest.mark.emulation
def test_ray_interface_smoke_round_trip(remote_probe):
    script = textwrap.dedent(
        """
        import json
        import os

        from eclypse.remote.utils.ray_interface import RayInterface

        interface = RayInterface()
        backend = interface.backend
        backend.init(
            address=os.environ["ECLYPSE_TEST_RAY_ADDRESS"],
            namespace=os.environ["ECLYPSE_TEST_RAY_NAMESPACE"],
        )
        try:
            reference = interface.put({"value": 3})
            print(json.dumps(interface.get(reference)))
        finally:
            backend.shutdown()
        """
    )

    assert remote_probe(Path(__file__).resolve().parents[2], script) == {"value": 3}
