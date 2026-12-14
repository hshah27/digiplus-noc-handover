"""R4–R6: down definition, 3-interval runs, site merging, planned containment."""

from __future__ import annotations

from backend.app.config import DetectionConfig
from backend.app.detection.incidents import detect_and_store_incidents

from .conftest import add_cell, add_processed, add_window


def test_single_down_interval_is_not_an_incident(db):
    add_cell(db, "C1", "S1")
    add_processed(db, "C1", "2026-12-07T10:00:00Z", avail=0)

    result = detect_and_store_incidents(db)

    assert result["total"] == 0
    assert result["single_down_intervals_ignored"] == 1
    assert db.execute("SELECT COUNT(*) FROM incidents").fetchone()[0] == 0


def test_two_consecutive_down_intervals_are_ignored(db):
    add_cell(db, "C1", "S1")
    add_processed(db, "C1", "2026-12-07T10:00:00Z", avail=0)
    add_processed(db, "C1", "2026-12-07T10:05:00Z", avail=0)

    result = detect_and_store_incidents(db)

    assert result["total"] == 0
    assert result["single_down_intervals_ignored"] == 2


def test_two_consecutive_down_intervals_count_under_original_rule(db):
    add_cell(db, "C1", "S1")
    add_processed(db, "C1", "2026-12-07T10:00:00Z", avail=0)
    add_processed(db, "C1", "2026-12-07T10:05:00Z", avail=0)

    result = detect_and_store_incidents(db, DetectionConfig(min_down_intervals=2))

    assert result["total"] == 1
    assert result["unplanned"] == 1


def test_three_consecutive_down_intervals_create_an_incident(db):
    add_cell(db, "C1", "S1")
    for ts in ("2026-12-07T10:00:00Z", "2026-12-07T10:05:00Z", "2026-12-07T10:10:00Z"):
        add_processed(db, "C1", ts, avail=0)

    result = detect_and_store_incidents(db)
    row = db.execute("SELECT * FROM incidents").fetchone()

    assert result["total"] == 1
    assert result["unplanned"] == 1
    assert row["start_ts"] == "2026-12-07T10:00:00Z"
    assert row["end_ts"] == "2026-12-07T10:15:00Z"
    assert row["duration_minutes"] == 15
    assert row["down_cell_intervals"] == 3
    assert row["affected_cell_count"] == 1
    assert row["planned"] == 0


def test_gap_breaks_the_run_and_both_halves_are_ignored(db):
    add_cell(db, "C1", "S1")
    add_processed(db, "C1", "2026-12-07T10:00:00Z", avail=0)
    # 10:05 is missing from the feed (not down), so the run restarts at 10:10.
    add_processed(db, "C1", "2026-12-07T10:10:00Z", avail=0)

    result = detect_and_store_incidents(db)

    assert result["total"] == 0
    assert result["single_down_intervals_ignored"] == 2


def test_overlapping_site_runs_merge_into_one_incident(db):
    add_cell(db, "C1", "S1")
    add_cell(db, "C2", "S1")
    for ts in ("2026-12-07T10:00:00Z", "2026-12-07T10:05:00Z", "2026-12-07T10:10:00Z"):
        add_processed(db, "C1", ts, avail=0)
    for ts in ("2026-12-07T10:05:00Z", "2026-12-07T10:10:00Z", "2026-12-07T10:15:00Z"):
        add_processed(db, "C2", ts, avail=0)

    result = detect_and_store_incidents(db)
    row = db.execute("SELECT * FROM incidents").fetchone()

    assert result["total"] == 1
    assert row["start_ts"] == "2026-12-07T10:00:00Z"
    assert row["end_ts"] == "2026-12-07T10:20:00Z"
    assert row["down_cell_intervals"] == 6
    assert row["affected_cell_count"] == 2
    assert set(__import__("json").loads(row["affected_cells"])) == {"C1", "C2"}


def test_sequential_site_runs_do_not_merge(db):
    add_cell(db, "C1", "S1")
    add_cell(db, "C2", "S1")
    for ts in ("2026-12-07T10:00:00Z", "2026-12-07T10:05:00Z", "2026-12-07T10:10:00Z"):
        add_processed(db, "C1", ts, avail=0)
    # Starts exactly when the first incident ends: touching, not overlapping.
    for ts in ("2026-12-07T10:15:00Z", "2026-12-07T10:20:00Z", "2026-12-07T10:25:00Z"):
        add_processed(db, "C2", ts, avail=0)

    result = detect_and_store_incidents(db)

    assert result["total"] == 2


def test_fully_contained_window_is_planned(db):
    add_cell(db, "C1", "S1")
    add_window(db, "CHG-1", "S1", "2026-12-07T09:55:00Z", "2026-12-07T10:20:00Z")
    for ts in ("2026-12-07T10:00:00Z", "2026-12-07T10:05:00Z", "2026-12-07T10:10:00Z"):
        add_processed(db, "C1", ts, avail=0)

    result = detect_and_store_incidents(db)
    row = db.execute("SELECT * FROM incidents").fetchone()

    assert result["planned"] == 1
    assert row["planned"] == 1
    assert row["ticket"] == "CHG-1"


def test_partially_covered_outage_is_unplanned(db):
    add_cell(db, "C1", "S1")
    # Window ends before the full outage: containment fails.
    add_window(db, "CHG-1", "S1", "2026-12-07T09:55:00Z", "2026-12-07T10:10:00Z")
    for ts in ("2026-12-07T10:00:00Z", "2026-12-07T10:05:00Z", "2026-12-07T10:10:00Z"):
        add_processed(db, "C1", ts, avail=0)

    result = detect_and_store_incidents(db)
    row = db.execute("SELECT * FROM incidents").fetchone()

    assert result["unplanned"] == 1
    assert row["planned"] == 0


def test_window_on_another_site_does_not_apply(db):
    add_cell(db, "C1", "S1")
    add_window(db, "CHG-1", "S2", "2026-12-07T09:55:00Z", "2026-12-07T10:15:00Z")
    for ts in ("2026-12-07T10:00:00Z", "2026-12-07T10:05:00Z", "2026-12-07T10:10:00Z"):
        add_processed(db, "C1", ts, avail=0)

    result = detect_and_store_incidents(db)

    assert result["unplanned"] == 1


def test_silence_after_decommissioning_is_not_an_outage(db):
    add_cell(db, "C1", "S1", status="decommissioned", decommissioned_at="2026-12-07T09:00:00Z")
    add_processed(db, "C1", "2026-12-07T10:00:00Z", avail=0)
    add_processed(db, "C1", "2026-12-07T10:05:00Z", avail=0)

    result = detect_and_store_incidents(db)

    assert result["total"] == 0
