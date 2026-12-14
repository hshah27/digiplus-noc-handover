"""End-to-end derived-table checks: R3 volumes, R4 down flag, R7 scale, audit."""

from __future__ import annotations

import json

from backend.app.processing.calculations import finalize

from .conftest import add_cell, add_raw


def test_finalize_applies_counter_reset_and_dictionary_override(db):
    add_cell(db, "C1", "S1", vendor="CHARLIE")
    add_raw(db, "C1", "2026-12-07T10:00:00Z", prb=0.5, avail=300, ingest_seq=1, counter=1_000)
    add_raw(db, "C1", "2026-12-07T10:05:00Z", prb=0.6, avail=0, ingest_seq=2, counter=3_000)
    add_raw(db, "C1", "2026-12-07T10:10:00Z", prb=None, avail=300, ingest_seq=3, counter=100)

    result = finalize(db)

    processed = db.execute("SELECT * FROM processed_readings ORDER BY ts").fetchall()
    volumes = [row["volume_bytes"] for row in processed]
    prbs = [row["prb_util"] for row in processed]
    downs = [row["is_down"] for row in processed]

    assert volumes == [0, 2_000, 100]
    assert result["counter_resets"] == 1
    assert prbs == [50.0, 60.0, None]
    assert result["prb_scales"]["CHARLIE"] == 100.0
    assert downs == [0, 1, 0]
    assert result["readings_processed"] == 3

    audit = json.loads(db.execute("SELECT value FROM meta WHERE key='audit'").fetchone()[0])
    assert audit["total_bytes"] == 2_100
    assert audit["prb_avg"] == 55.0
    assert audit["data_start"] == "2026-12-07T10:00:00Z"
    assert audit["data_end"] == "2026-12-07T10:10:00Z"
    assert audit["intervals"] == 3


def test_missing_interval_is_not_down(db):
    add_cell(db, "C1", "S1")
    add_raw(db, "C1", "2026-12-07T10:00:00Z", avail=300, counter=1_000)
    # 10:05 has no row at all; 10:10 is present and healthy.
    add_raw(db, "C1", "2026-12-07T10:10:00Z", avail=300, counter=2_000)

    finalize(db)

    assert db.execute("SELECT SUM(is_down) FROM processed_readings").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM processed_readings").fetchone()[0] == 2
    audit = json.loads(db.execute("SELECT value FROM meta WHERE key='audit'").fetchone()[0])
    assert audit["missing_slots_all_cells"] == 1


def test_finalize_is_idempotent(db):
    add_cell(db, "C1", "S1")
    add_raw(db, "C1", "2026-12-07T10:00:00Z", avail=300, counter=1_000)
    add_raw(db, "C1", "2026-12-07T10:05:00Z", avail=300, counter=2_000)

    first = finalize(db)
    second = finalize(db)

    assert first["readings_processed"] == second["readings_processed"] == 2
    assert db.execute("SELECT COUNT(*) FROM processed_readings").fetchone()[0] == 2
    assert db.execute("SELECT COUNT(*) FROM traffic_5min").fetchone()[0] == 2
