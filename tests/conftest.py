"""Shared fixtures: every test gets a private in-memory database."""

from __future__ import annotations

import sqlite3

import pytest

from backend.app.database import SCHEMA


def open_memory_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


@pytest.fixture()
def db() -> sqlite3.Connection:
    conn = open_memory_db()
    try:
        yield conn
    finally:
        conn.close()


def add_cell(conn, cell_id, site_id, cluster="CL-01", vendor="ALPHA", status="active", decommissioned_at=None):
    conn.execute(
        "INSERT INTO cells(cell_id, site_id, cluster, vendor, band_mhz, status, decommissioned_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (cell_id, site_id, cluster, vendor, 1800, status, decommissioned_at),
    )


def add_processed(conn, cell_id, ts, volume=0, prb=None, avail=300, is_down=None):
    down = (1 if avail == 0 else 0) if is_down is None else is_down
    conn.execute(
        "INSERT INTO processed_readings(cell_id, ts, ingest_seq, dl_bytes_total, volume_bytes, prb_util, avail_sec, is_down) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (cell_id, ts, 1, 0, volume, prb, avail, down),
    )


def add_raw(conn, cell_id, ts, volume_bytes=0, prb=10.0, avail=300, ingest_seq=1, counter=0):
    conn.execute(
        "INSERT INTO readings(cell_id, ts, ingest_seq, dl_bytes_total, prb_util, avail_sec) VALUES(?,?,?,?,?,?)",
        (cell_id, ts, ingest_seq, counter, prb, avail),
    )


def add_window(conn, ticket, site_id, start_utc, end_utc, start_ist="", end_ist=""):
    conn.execute(
        "INSERT INTO maintenance_windows(ticket, site_id, activity, start_ist, end_ist, start_utc, end_utc) "
        "VALUES(?,?,?,?,?,?,?)",
        (ticket, site_id, "planned works", start_ist, end_ist, start_utc, end_utc),
    )
