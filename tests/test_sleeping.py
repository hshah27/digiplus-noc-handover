"""Sleeping-cell rules: available but zero traffic, versus the same clock time yesterday."""

from __future__ import annotations

import json

from backend.app.detection.sleeping import detect_and_store_sleeping

from .conftest import add_cell, add_processed, add_raw


def _seed_day1_traffic(db, cell_id="C1", volume=1_000_000_000):
    times = [f"2026-12-07T10:{minute:02d}:00Z" for minute in range(0, 30, 5)]
    for ts in times:
        add_raw(db, cell_id, ts, prb=20.0)
        add_processed(db, cell_id, ts, volume=volume, prb=20.0)


def _seed_zero_window(db, cell_id="C1", volume=0, count=6, skip=()):
    times = [f"2026-12-08T10:{minute:02d}:00Z" for minute in range(0, 5 * count, 5)]
    for ts in times:
        if ts[14:16] in skip:
            continue
        add_raw(db, cell_id, ts, prb=3.0)
        add_processed(db, cell_id, ts, volume=volume, prb=3.0, avail=300)


def test_sustained_zero_traffic_while_available_is_a_suspect(db):
    add_cell(db, "C1", "S1")
    _seed_day1_traffic(db)
    _seed_zero_window(db)

    result = detect_and_store_sleeping(db)
    row = db.execute("SELECT * FROM sleeping_suspects").fetchone()
    evidence = json.loads(row["evidence_json"])

    assert result["count"] == 1
    assert row["cell_id"] == "C1"
    assert row["start_ts"] == "2026-12-08T10:00:00Z"
    assert row["end_ts"] == "2026-12-08T10:30:00Z"
    assert row["intervals_zero"] == 6
    assert row["observed_gb"] == 0
    assert row["observed_ratio"] == 0
    assert row["availability_pct"] == 100.0
    assert row["baseline_mb"] == 1000.0
    assert evidence["baseline_day"] == "2026-12-07"
    assert evidence["target_day"] == "2026-12-08"
    assert evidence["zero_samples"][0]["avail_sec"] == 300


def test_suspect_evidence_compares_matched_rrc_and_latest_availability(db):
    add_cell(db, "C1", "S1")
    _seed_day1_traffic(db)
    _seed_zero_window(db)
    db.execute(
        "UPDATE readings SET rrc_conn=20 WHERE ts LIKE '2026-12-07T10:%'"
    )
    db.execute(
        "UPDATE readings SET rrc_conn=5 WHERE ts LIKE '2026-12-08T10:%'"
    )
    add_raw(
        db,
        "C1",
        "2026-12-08T10:30:00Z",
        avail=150,
        ingest_seq=20,
        counter=1_000_000_100,
    )
    add_processed(db, "C1", "2026-12-08T10:30:00Z", volume=100, avail=150)
    db.execute(
        "UPDATE readings SET rrc_conn=2 WHERE ts='2026-12-08T10:30:00Z'"
    )

    detect_and_store_sleeping(db)
    row = db.execute("SELECT * FROM sleeping_suspects").fetchone()
    evidence = json.loads(row["evidence_json"])
    comparison = evidence["connected_user_comparison"]

    assert comparison == {
        "baseline_avg": 20.0,
        "window_avg": 5.0,
        "change": -15.0,
        "change_pct": -75.0,
        "matched_intervals": 6,
    }
    assert evidence["latest_availability_pct"] == 50.0
    assert evidence["latest_availability_ts"] == "2026-12-08T10:30:00Z"
    assert "sustained zero-traffic" in evidence["note"]


def test_quiet_baseline_is_not_sleeping(db):
    add_cell(db, "C1", "S1")
    _seed_day1_traffic(db, volume=1_000_000)  # 1 MB / 5 min: never carried traffic
    _seed_zero_window(db)

    result = detect_and_store_sleeping(db)

    assert result["count"] == 0


def test_traffic_at_the_same_time_yesterday_is_required(db):
    add_cell(db, "C1", "S1")
    # Baseline exists only at 12:00; the zero window is at 10:00.
    for ts in ("2026-12-07T12:00:00Z", "2026-12-07T12:05:00Z"):
        add_raw(db, "C1", ts)
        add_processed(db, "C1", ts, volume=1_000_000_000)
    _seed_zero_window(db)

    result = detect_and_store_sleeping(db)

    assert result["count"] == 0


def test_window_shorter_than_threshold_is_ignored(db):
    add_cell(db, "C1", "S1")
    _seed_day1_traffic(db)
    _seed_zero_window(db, count=5)  # 25 minutes < 30-minute minimum

    result = detect_and_store_sleeping(db)

    assert result["count"] == 0


def test_down_intervals_break_the_zero_traffic_window(db):
    add_cell(db, "C1", "S1")
    _seed_day1_traffic(db)
    _seed_zero_window(db, count=6, skip=("15",))
    # A genuine outage in the middle of the quiet period is not sleep evidence.
    add_raw(db, "C1", "2026-12-08T10:15:00Z", avail=0)
    add_processed(db, "C1", "2026-12-08T10:15:00Z", volume=0, avail=0)

    result = detect_and_store_sleeping(db)
    row = db.execute("SELECT * FROM sleeping_suspects").fetchone()

    # The remaining 10:15..10:25 run is only 3 intervals, so nothing qualifies.
    assert result["count"] == 0
    assert row is None


def test_the_first_row_of_the_day_is_not_sleep_evidence(db):
    add_cell(db, "C1", "S1")
    _seed_day1_traffic(db)
    # First counter reading of the target day is structurally zero (R3).
    for ts in [f"2026-12-08T00:{minute:02d}:00Z" for minute in range(0, 30, 5)]:
        add_raw(db, "C1", ts)
        add_processed(db, "C1", ts, volume=0, avail=300)

    result = detect_and_store_sleeping(db)

    assert result["count"] == 0
