"""Read run artifacts independently of the simulator process."""

from __future__ import annotations

import json
import sys
from heapq import nsmallest
from math import isfinite
from operator import itemgetter
from typing import (
    TYPE_CHECKING,
    Any,
    cast,
)

from eclypse.cli.components import (
    Parameters,
    builtins,
    resolve,
    selection,
)
from eclypse.utils.defaults import DEFAULT_REPORT_BACKEND

if TYPE_CHECKING:
    from pathlib import Path

# Lazy slices use a 32-bit length in standard Polars builds.
_MAX_POLARS_SLICE = 2**32 - 1


def encode_json(data: Any, *, indent: int | None = None) -> str:
    """Encode CLI output, representing non-finite numeric values as null."""
    return json.dumps(_finite_values(data), default=str, allow_nan=False, indent=indent)


def _finite_values(value: Any) -> Any:
    if isinstance(value, float) and not isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _finite_values(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite_values(item) for item in value]
    return value


def manifest(path: Path) -> dict:
    """Read CLI run metadata if present."""
    source = path / "manifest.json"
    return json.loads(source.read_text(encoding="utf-8")) if source.exists() else {}


def write_manifest(path: Path, data: dict) -> None:
    """Publish run metadata atomically with the artifacts currently on disk."""
    target = path / "manifest.json"
    temporary = target.with_suffix(".tmp")
    data["artifacts"] = {
        child.name: str(child) for child in sorted(path.iterdir()) if child != temporary
    }
    data["artifacts"][target.name] = str(target)
    temporary.write_text(encode_json(data, indent=2), encoding="utf-8")
    temporary.replace(target)


def _open_report(
    path: Path,
    stored: dict,
    backend: str | None,
    format_: str | None,
    project: Path,
    settings: list[str],
):
    from eclypse.report import (
        FrameBackend,
        Report,
    )

    recorded = stored.get("config", {}).get("report_backend")
    chosen: Any = DEFAULT_REPORT_BACKEND
    params = Parameters.parse(settings)
    if backend:
        alias, name = selection(backend)
        chosen = resolve(project, "backend", name).load()
        if not isinstance(chosen, FrameBackend) and callable(chosen):
            chosen = chosen(**params.take(alias, chosen, {}))
    elif isinstance(recorded, str) and recorded in builtins("backend"):
        chosen = recorded
    params.finish()
    return Report(path, backend=chosen, report_format=cast("Any", format_))


def summary(
    path: Path, project: Path, backend: str | None, settings: list[str]
) -> dict:
    """Return run status and an available report summary."""
    data = manifest(path)
    try:
        description = _open_report(
            path, data, backend, None, project, settings
        ).describe()
    except FileNotFoundError:
        if not data:
            raise
        description = None
    return {
        "status": data.get("status"),
        "run_dir": str(path),
        "summary": description,
        "artifacts": data.get("artifacts", {}),
    }


def query(
    path: Path,
    kind: str,
    backend: str | None,
    format_: str | None,
    filters: dict,
    start: int,
    stop: int,
    every: int,
    columns: list[str],
    limit: int,
    offset: int,
    project: Path,
    settings: list[str],
) -> dict:
    """Read a bounded result page with validated filters and columns."""
    from eclypse.report.schema import DEFAULT_REPORT_HEADERS

    if kind not in DEFAULT_REPORT_HEADERS or stop < start:
        raise ValueError("Invalid report type or event range")
    valid = DEFAULT_REPORT_HEADERS[kind]
    if unknown := (set(filters) | set(columns)) - set(valid):
        raise ValueError(f"Unknown columns for {kind}: {', '.join(sorted(unknown))}")
    view = _open_report(path, manifest(path), backend, format_, project, settings)
    frame = view.query(kind).range(start, stop).step(every).where(**filters).to_frame()
    polars = sys.modules.get("polars")
    if (
        polars is not None
        and isinstance(frame, polars.LazyFrame)
        and limit < _MAX_POLARS_SLICE
        and offset <= sys.maxsize
    ):
        page = frame.slice(offset, limit + 1)
        if columns:
            page = page.select(columns)
        page = page.collect()
        truncated = len(page) > limit
        page = page.head(limit)
    else:
        if hasattr(frame, "collect"):
            frame = frame.collect()
        page = frame[offset : offset + limit]
        if columns:
            page = page[columns]
        truncated = len(frame) > offset + limit
    rows = (
        page.to_dicts()
        if hasattr(page, "to_dicts")
        else json.loads(page.to_json(orient="records"))
    )
    return {
        "rows": rows,
        "limit": limit,
        "offset": offset,
        "truncated": truncated,
    }


def monitor(path: Path, limit: int, offset: int) -> dict:
    """Read service monitoring rows from the dedicated JSON report."""
    from eclypse.report.backend import (
        get_report_source,
        iter_jsonl_rows,
    )
    from eclypse.utils.constants import SERVICE_MONITOR

    if not path.is_dir():
        raise FileNotFoundError(f"Run directory not found: {path}")
    source = get_report_source(path / "json", "service", "json")
    rows = iter_jsonl_rows(source, "service") if source.exists() else ()
    end = offset + limit
    filtered = nsmallest(
        end + 1,
        (row for row in rows if row["callback_id"] == SERVICE_MONITOR),
        key=itemgetter("timestamp"),
    )
    return {
        "rows": filtered[offset:end],
        "truncated": len(filtered) > end,
    }
