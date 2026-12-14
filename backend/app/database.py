"""SQLite schema and connection helpers.

SQLite is intentional here: the challenge asks for a compact, inspectable
store and the workload (roughly 274k canonical readings) is well within its
comfort zone.  WAL mode lets the read-only API serve the dashboard while the
streaming ingestion writer is still running.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .config import DB_PATH

SCHEMA = r"""
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

CREATE TABLE IF NOT EXISTS cells (
    cell_id          TEXT PRIMARY KEY,
    site_id          TEXT NOT NULL,
    cluster          TEXT,
    vendor           TEXT NOT NULL,
    band_mhz         INTEGER,
    status           TEXT NOT NULL DEFAULT 'active',
    decommissioned_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_cells_site ON cells(site_id);

CREATE TABLE IF NOT EXISTS maintenance_windows (
    ticket      TEXT PRIMARY KEY,
    site_id     TEXT NOT NULL,
    activity    TEXT,
    start_ist   TEXT NOT NULL,
    end_ist     TEXT NOT NULL,
    start_utc   TEXT NOT NULL,
    end_utc     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_maint_site ON maintenance_windows(site_id);

-- Canonical readings.  The primary key enforces R1: one row per cell/interval.
-- The ingest_seq guard makes a later duplicate replace an earlier reading.
CREATE TABLE IF NOT EXISTS readings (
    cell_id        TEXT NOT NULL,
    ts             TEXT NOT NULL,
    ingest_seq     INTEGER NOT NULL,
    dl_bytes_total INTEGER NOT NULL,
    prb_util       REAL,
    rrc_conn       INTEGER,
    drop_calls     INTEGER,
    call_attempts  INTEGER,
    avail_sec      INTEGER NOT NULL,
    line_no        INTEGER,
    late           INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (cell_id, ts)
);
CREATE INDEX IF NOT EXISTS idx_readings_ts ON readings(ts);
CREATE INDEX IF NOT EXISTS idx_readings_seq ON readings(ingest_seq);

CREATE TABLE IF NOT EXISTS ingest_errors (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    line_no    INTEGER,
    ingest_seq INTEGER,
    reason     TEXT NOT NULL,
    raw        TEXT
);

CREATE TABLE IF NOT EXISTS ingest_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ingest_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    status        TEXT NOT NULL,
    workers       INTEGER,
    rows_read     INTEGER NOT NULL DEFAULT 0,
    rows_skipped  INTEGER NOT NULL DEFAULT 0,
    accepted      INTEGER NOT NULL DEFAULT 0,
    duplicates    INTEGER NOT NULL DEFAULT 0,
    invalid       INTEGER NOT NULL DEFAULT 0,
    late          INTEGER NOT NULL DEFAULT 0,
    last_seq      INTEGER,
    last_line     INTEGER,
    total_rows    INTEGER,
    error         TEXT
);

-- Derived in one deterministic pass after ingestion.  Keeping this table
-- separate from `readings` means a late duplicate can always be re-processed
-- without touching the raw evidence.
CREATE TABLE IF NOT EXISTS processed_readings (
    cell_id        TEXT NOT NULL,
    ts             TEXT NOT NULL,
    ingest_seq     INTEGER NOT NULL,
    dl_bytes_total INTEGER NOT NULL,
    volume_bytes   INTEGER NOT NULL,
    prb_util       REAL,
    avail_sec      INTEGER NOT NULL,
    is_down        INTEGER NOT NULL,
    PRIMARY KEY (cell_id, ts)
);
CREATE INDEX IF NOT EXISTS idx_processed_ts ON processed_readings(ts);
CREATE INDEX IF NOT EXISTS idx_processed_cell_ts ON processed_readings(cell_id, ts);

CREATE TABLE IF NOT EXISTS traffic_5min (
    ts              TEXT PRIMARY KEY,
    volume_bytes    INTEGER NOT NULL,
    cells_reporting INTEGER NOT NULL,
    prb_avg         REAL,
    down_cells      INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS incidents (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id             TEXT NOT NULL,
    cluster             TEXT,
    start_ts            TEXT NOT NULL,
    end_ts              TEXT NOT NULL,
    duration_minutes    INTEGER NOT NULL,
    down_cell_intervals INTEGER NOT NULL,
    affected_cells      TEXT NOT NULL,
    affected_cell_count INTEGER NOT NULL,
    planned             INTEGER NOT NULL,
    ticket              TEXT,
    activity            TEXT,
    window_start_utc    TEXT,
    window_end_utc      TEXT
);
CREATE INDEX IF NOT EXISTS idx_inc_start ON incidents(start_ts);

CREATE TABLE IF NOT EXISTS sleeping_suspects (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    cell_id             TEXT NOT NULL,
    site_id             TEXT NOT NULL,
    cluster             TEXT,
    vendor              TEXT,
    day                 TEXT NOT NULL,
    start_ts            TEXT NOT NULL,
    end_ts              TEXT NOT NULL,
    intervals_zero      INTEGER NOT NULL,
    missing_intervals   INTEGER NOT NULL,
    availability_pct    REAL NOT NULL,
    baseline_mb         REAL NOT NULL,
    expected_gb         REAL NOT NULL,
    observed_gb         REAL NOT NULL,
    observed_ratio      REAL NOT NULL,
    confidence          TEXT NOT NULL,
    evidence_json       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sleep_start ON sleeping_suspects(start_ts);

CREATE TABLE IF NOT EXISTS audit_summary (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS detection_config_versions (
    version     INTEGER PRIMARY KEY,
    config_json TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS handover_snapshots (
    stage        TEXT PRIMARY KEY CHECK(stage IN ('baseline', 'change-request')),
    source       TEXT NOT NULL,
    captured_at  TEXT NOT NULL,
    snapshot_json TEXT NOT NULL
);
"""


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def get_state(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM ingest_state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO ingest_state(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )
