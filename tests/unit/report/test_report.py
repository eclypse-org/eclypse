from __future__ import annotations

from pathlib import Path
from sys import maxsize
from types import SimpleNamespace

import numpy as np
import pytest

from eclypse.report.query import ReportQuery
from eclypse.report.report import (
    REPORT_TYPES,
    Report,
    _column_values,
    _frame_row_count,
)


def test_report_query_and_filtering(csv_report_dir: Path, list_frame_backend):
    report = Report(csv_report_dir, backend=list_frame_backend)

    service_frame = report.service(service_ids="worker")
    query_frame = (
        report.query("service")
        .range(1, 2)
        .step(1)
        .where(service_id="worker")
        .to_frame()
    )

    assert report.backend_name == "list"
    assert report.report_format == "csv"
    assert len(service_frame) == 2
    assert query_frame == service_frame
    assert isinstance(report.query("service"), ReportQuery)

    report.stats["service"] = [
        {
            **service_frame[0],
            "application_id": app,
            "callback_id": metric,
            "value": value,
        }
        for app, metric, value in (
            ("shop", "placement", 1),
            ("other", "placement", 2),
            ("shop", "load", 3),
        )
    ]
    assert [row["value"] for row in report.service(application_ids="shop")] == [1, 3]
    assert [
        row["value"]
        for row in report.query("service").where(callback_id="placement").to_frame()
    ] == [1, 2]
    assert [
        row["value"]
        for row in report.query("service")
        .where(application_id="shop", callback_id="placement")
        .to_frame()
    ] == [1]
    assert report.service(application_ids="absent") == []


def test_lazy_report_filters_without_collecting_bounds(csv_report_dir):
    pl = pytest.importorskip("polars")
    report = Report(csv_report_dir, backend="polars_lazy")
    empty = pl.LazyFrame()
    assert report.filter(empty) is empty
    frame = pl.LazyFrame({"n_event": [1, 2], "callback_id": ["keep", "skip"]})
    page = report.filter(frame, report_range=(0, maxsize + 1), callback_id="keep")
    assert page.collect().to_dicts() == [{"n_event": 1, "callback_id": "keep"}]
    assert (
        report.filter(frame, report_range=(maxsize + 1, maxsize + 2))
        .collect()
        .is_empty()
    )


def test_report_supports_multiple_views_and_config(
    csv_report_dir: Path, list_frame_backend
):
    report = Report(csv_report_dir, backend=list_frame_backend)
    report.application()
    report.service()
    report.simulation()
    report.stats["interaction"] = [
        {
            "timestamp": "2026-01-01T00:00:00",
            "event_id": "step",
            "n_event": 1,
            "callback_id": "network",
            "application_id": "shop",
            "source": "gateway",
            "target": "worker",
            "value": 4.0,
        }
    ]
    report.stats["infrastructure"] = [
        {
            "timestamp": "2026-01-01T00:00:00",
            "event_id": "step",
            "n_event": 1,
            "callback_id": "capacity",
            "value": 10,
        }
    ]
    report.stats["node"] = [
        {
            "timestamp": "2026-01-01T00:00:00",
            "event_id": "step",
            "n_event": 1,
            "callback_id": "cpu",
            "node_id": "edge-a",
            "value": 2.0,
        }
    ]
    report.stats["link"] = [
        {
            "timestamp": "2026-01-01T00:00:00",
            "event_id": "step",
            "n_event": 1,
            "callback_id": "latency",
            "source": "edge-a",
            "target": "edge-b",
            "value": 5.0,
        }
    ]

    assert report.config["report_format"] == "csv"
    assert report.application()[0]["application_id"] == "shop"
    assert len(report.simulation()) == 2
    assert report.interaction(sources=["gateway"])[0]["target"] == "worker"
    assert report.infrastructure()[0]["value"] == 10
    assert report.node(node_ids=["edge-a"])[0]["node_id"] == "edge-a"
    assert report.link(targets=["edge-b"])[0]["source"] == "edge-a"
    assert set(report.get_dataframes(["simulation", "service"])) == {
        "simulation",
        "service",
    }
    assert set(report.get_dataframes()) == set(REPORT_TYPES)

    with pytest.raises(ValueError, match="Invalid report type"):
        report.get_dataframes(["unsupported"])  # type: ignore[list-item]


def test_report_filter_ignores_unknown_columns(
    csv_report_dir: Path, list_frame_backend
):
    report = Report(csv_report_dir, backend=list_frame_backend)
    df = report.service()

    filtered = report.filter(df, report_range=(1, 1), report_step=1, unknown="value")
    filtered_in = report.filter(df, service_id=["gateway", "worker"])

    assert filtered == [df[1]]
    assert filtered_in == df
    assert report.filter([], service_id=["gateway"]) == []


@pytest.mark.parametrize("backend", ["list", "pandas", "polars", "polars_lazy"])
def test_report_describe_summarises_available_frames(
    csv_report_dir: Path, list_frame_backend, backend
):
    report = Report(
        csv_report_dir, backend=list_frame_backend if backend == "list" else backend
    )

    description = report.describe()

    assert "6 rows x 3 steps x 3 metrics" in description
    assert "1 applications" in description
    assert "application: 1 rows, 1 metrics" in description
    assert "service: 3 rows, 1 metrics" in description
    assert "simulation: 2 rows, 1 metrics" in description


def test_report_describe_handles_missing_and_unloaded_frames(
    csv_report_dir, list_frame_backend
):
    report = Report(csv_report_dir, backend=list_frame_backend)
    report.stats = dict.fromkeys(REPORT_TYPES)

    assert report.describe() == "0 rows x 0 steps x 0 metrics | 0 applications"


def test_report_summary_helpers_handle_frames_without_length():
    assert _frame_row_count(object()) == 0
    assert _column_values(object(), "value") == []


@pytest.mark.parametrize("series", [np.array([1, 2]), (1, 2)])
def test_report_summary_accepts_array_and_iterable_columns(series):
    class Frame:
        columns = ["value"]

        def __getitem__(self, column):
            assert column == "value"
            return series

    assert _column_values(Frame(), "value") == [1, 2]
    assert _column_values(Frame(), "missing") == []


def test_report_summary_accepts_column_without_null_filter():
    frame = SimpleNamespace(
        columns=["value"],
        get_column=lambda column: SimpleNamespace(to_list=lambda: [column]),
    )
    assert _column_values(frame, "value") == ["value"]


def test_report_config_and_report_format_fallbacks(tmp_path: Path, list_frame_backend):
    explicit_path = tmp_path / "explicit"
    (explicit_path / "csv").mkdir(parents=True)
    (explicit_path / "config.json").write_text(
        '{"report_format": "json", "name": "explicit"}',
        encoding="utf-8",
    )
    explicit_report = Report(
        explicit_path, backend=list_frame_backend, report_format="csv"
    )

    assert explicit_report.report_format == "csv"
    assert explicit_report.config["name"] == "explicit"

    fallback_path = tmp_path / "fallback"
    (fallback_path / "csv").mkdir(parents=True)
    (fallback_path / "config.json").write_text('{"name": "fallback"}', encoding="utf-8")
    fallback_report = Report(fallback_path, backend=list_frame_backend)

    assert fallback_report.report_format == "csv"
    assert fallback_report.config["name"] == "fallback"


def test_report_supports_simulation_filters_and_frame_errors(
    csv_report_dir,
    list_frame_backend,
):
    report = Report(csv_report_dir, backend=list_frame_backend)

    assert report.simulation(event_ids="stop") == [
        {
            "timestamp": "2026-01-01T00:00:02",
            "event_id": "stop",
            "n_event": 2,
            "callback_id": "step_number",
            "value": 2,
        }
    ]

    report.stats["service"] = None

    with pytest.raises(RuntimeError, match="could not be loaded"):
        report.frame("service")

    with pytest.raises(FileNotFoundError, match="No csv report files found"):
        Report(csv_report_dir.parent / "missing", backend=list_frame_backend)
