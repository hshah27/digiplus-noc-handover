"""R1 duplicate handling and worker-side row validation."""

from __future__ import annotations

from backend.app.database import connect, init_schema
from backend.app.ingestion.parser import parse_line
from backend.app.ingestion.pipeline import UPSERT, ingest, row_lag_minutes


def _reading(seq, counter):
    return (
        "MH1234-1",
        "2026-12-07T10:00:00Z",
        seq,
        counter,
        21.5,
        3,
        0,
        8,
        300,
        2,
        0,
    )


def _stored(db):
    return db.execute("SELECT * FROM readings").fetchone()


def test_highest_ingest_seq_wins_regardless_of_arrival_order(db):
    db.execute(UPSERT, _reading(10, 5_000))
    db.execute(UPSERT, _reading(5, 99_999))  # older row arrives late
    row = _stored(db)
    assert row["ingest_seq"] == 10
    assert row["dl_bytes_total"] == 5_000

    db.execute(UPSERT, _reading(12, 7_000))  # newer row replaces it
    row = _stored(db)
    assert row["ingest_seq"] == 12
    assert row["dl_bytes_total"] == 7_000


def test_duplicate_insert_does_not_create_a_second_row(db):
    db.execute(UPSERT, _reading(1, 100))
    db.execute(UPSERT, _reading(1, 100))
    count = db.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
    assert count == 1


def test_row_lag_is_zero_for_on_time_or_first_rows():
    assert row_lag_minutes("2026-12-07T10:00:00Z", None) == 0
    assert row_lag_minutes("2026-12-07T10:00:00Z", "2026-12-07T10:00:00Z") == 0
    assert row_lag_minutes("2026-12-07T10:05:00Z", "2026-12-07T10:00:00Z") == 0


def test_row_lag_measures_reordering_window():
    assert row_lag_minutes("2026-12-07T09:05:00Z", "2026-12-07T10:00:00Z") == 55
    assert row_lag_minutes("2026-12-07T08:00:00Z", "2026-12-07T10:00:00Z") == 120
    assert row_lag_minutes("2026-12-07T07:59:00Z", "2026-12-07T10:00:00Z") == 121


def test_ingest_accepts_rows_over_two_hours_late_and_keeps_highest_sequence(tmp_path):
    db_path = tmp_path / "late.sqlite3"
    csv_path = tmp_path / "late.csv"
    conn = connect(db_path)
    init_schema(conn)
    conn.executemany(
        """
        INSERT INTO readings(cell_id, ts, ingest_seq, dl_bytes_total, avail_sec)
        VALUES(?, ?, ?, ?, ?)
        """,
        [
            ("MH1397-3", "2026-12-08T10:00:00Z", 1, 1000, 300),
            ("MH1397-3", "2026-12-08T13:00:00Z", 2, 2000, 300),
        ],
    )
    conn.commit()
    conn.close()
    csv_path.write_text(
        "ingest_seq,ts,cell_id,dl_bytes_total,prb_util,rrc_conn,drop_calls,call_attempts,avail_sec\n"
        "3,2026-12-08T10:00:00Z,MH1397-3,1500,20,1,0,1,300\n"
        "4,2026-12-08T10:05:00Z,MH1397-3,1750,20,1,0,1,300\n",
        encoding="utf-8",
    )

    result = ingest(csv_path, db_path, workers=1, finalize=False)

    conn = connect(db_path)
    rows = conn.execute(
        "SELECT ts, ingest_seq, dl_bytes_total, late FROM readings WHERE ts < '2026-12-08T13:00:00Z' ORDER BY ts"
    ).fetchall()
    raw_total = conn.execute(
        "SELECT value FROM ingest_state WHERE key='raw_rows_total'"
    ).fetchone()["value"]
    conn.close()
    assert result["accepted"] == 2
    assert result["new_intervals"] == 1
    assert result["replacements"] == 1
    assert result["invalid"] == 0
    assert result["late"] == 2
    assert [(row["ingest_seq"], row["dl_bytes_total"], row["late"]) for row in rows] == [
        (3, 1500, 1),
        (4, 1750, 1),
    ]
    assert raw_total == "2"


def test_parser_accepts_a_valid_row_and_keeps_blank_prb_blank():
    result = parse_line((2, "7,2026-12-07T10:00:00Z,MH1234-1,1000,,4,0,9,300"))
    assert result["ok"] is True
    assert result["prb_util"] is None
    assert result["avail_sec"] == 300


def test_parser_rejects_wrong_column_count():
    result = parse_line((2, "7,2026-12-07T10:00:00Z,MH1234-1"))
    assert result["ok"] is False
    assert "9 columns" in result["reason"]


def test_parser_rejects_unknown_cell_and_bad_timestamp():
    assert parse_line((2, "7,2026-12-07T10:00:00Z,XX1,0,10,0,0,0,300"))["ok"] is False
    assert parse_line((2, "7,07-12-2026 10:00,MH1234-1,0,10,0,0,0,300"))["ok"] is False


def test_parser_rejects_impossible_availability_and_prb():
    assert parse_line((2, "7,2026-12-07T10:00:00Z,MH1234-1,0,10,0,0,0,301"))["ok"] is False
    assert parse_line((2, "7,2026-12-07T10:00:00Z,MH1234-1,0,101,0,0,0,300"))["ok"] is False
