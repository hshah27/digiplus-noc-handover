"""Primary-feed and late-supplement handover snapshots stay distinct."""

from __future__ import annotations

import pytest

from backend.app.config import DetectionConfig, KPI_CSV, KPI_LATE_CSV
from backend.app.ingestion.pipeline import _validate_stage
from backend.app.processing.calculations import finalize
from backend.app.processing.handover import capture_snapshot, get_snapshots

from .conftest import add_cell, add_raw


def _ingestion(rows_read: int = 2) -> dict:
    return {
        "rows_read": rows_read,
        "accepted": rows_read,
        "new_intervals": rows_read,
        "replacements": 0,
        "duplicates": 0,
        "invalid": 0,
        "late": 0,
        "last_seq": rows_read,
    }


def test_handover_snapshots_separate_baseline_and_change_request(db):
    add_cell(db, "C1", "S1")
    add_raw(
        db,
        "C1",
        "2026-12-07T10:00:00Z",
        counter=1_000_000_000,
        prb=40,
        ingest_seq=1,
    )
    add_raw(
        db,
        "C1",
        "2026-12-07T10:05:00Z",
        counter=2_000_000_000,
        prb=60,
        ingest_seq=2,
    )
    baseline_config = DetectionConfig(min_down_intervals=2)
    finalize(db, baseline_config)

    baseline = capture_snapshot(
        db,
        "baseline",
        "data/kpi_5min.csv",
        _ingestion(),
        baseline_config,
    )

    add_raw(
        db,
        "C1",
        "2026-12-07T10:10:00Z",
        counter=3_000_000_000,
        prb=80,
        ingest_seq=3,
    )
    change_request_config = DetectionConfig(min_down_intervals=3)
    finalize(db, change_request_config)
    change_request = capture_snapshot(
        db,
        "change-request",
        "data/kpi_late.csv",
        _ingestion(1),
        change_request_config,
    )

    snapshots = get_snapshots(db)
    assert baseline["answers"] == {
        "A1": 2,
        "A2": 1.0,
        "A3": 0,
        "A4": 50.0,
        "A5": [],
    }
    assert change_request["answers"] == {"A6": 2.0, "A7": 0}
    assert baseline["detection_config"]["min_down_intervals"] == 2
    assert change_request["detection_config"]["min_down_intervals"] == 3
    assert snapshots["baseline"]["answers"] == baseline["answers"]
    assert snapshots["change_request"]["answers"] == change_request["answers"]


def test_change_request_snapshot_requires_a_baseline(db):
    with pytest.raises(ValueError, match="baseline stage"):
        capture_snapshot(db, "change-request", "data/kpi_late.csv", _ingestion())


def test_handover_stage_requires_the_matching_feed_and_checkpoint_mode():
    _validate_stage("baseline", KPI_CSV, resume=False, finalize=True)
    _validate_stage("change-request", KPI_LATE_CSV, resume=True, finalize=True)

    with pytest.raises(ValueError, match="primary"):
        _validate_stage("baseline", KPI_LATE_CSV, resume=False, finalize=True)
    with pytest.raises(ValueError, match="checkpoint"):
        _validate_stage("change-request", KPI_LATE_CSV, resume=False, finalize=True)
