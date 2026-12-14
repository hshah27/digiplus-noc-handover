"""Business calculations (R2/R3/R7) and the finalisation pass."""

from __future__ import annotations

import json
from datetime import datetime

from ..config import GB, INTERVAL_MINUTES, DetectionConfig, load_detection_config
from ..database import get_state, set_meta
from ..detection.incidents import detect_and_store_incidents
from ..detection.sleeping import detect_and_store_sleeping
from .volumes import compute_volume, normalise_prb, vendor_prb_scales


def _json(value) -> str:
    return json.dumps(value, separators=(",", ":"), default=str)


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _grid_intervals(start: str | None, end: str | None) -> int:
    """Number of 5-minute slots on the feed's uniform grid.

    Counting DISTINCT timestamps would silently hide a timestamp that is
    missing for every cell at once; deriving the grid from the window keeps
    the missing-slot audit honest.
    """
    if not start or not end:
        return 0
    span = _dt(end) - _dt(start)
    return int(span.total_seconds() // (INTERVAL_MINUTES * 60)) + 1


def finalize(conn, config: DetectionConfig | None = None) -> dict:
    """Rebuild all derived tables from canonical readings.

    This is deliberately idempotent: it can be called after ingestion, after a
    detection threshold change, or from the API's recalculation endpoint.
    """
    config = config or load_detection_config()
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        result = _finalize(conn, config)
        conn.commit()
        return result
    except Exception:
        conn.rollback()
        raise


def _finalize(conn, config: DetectionConfig) -> dict:
    conn.execute("DELETE FROM processed_readings")
    conn.execute("DELETE FROM traffic_5min")
    conn.execute("DELETE FROM incidents")
    conn.execute("DELETE FROM sleeping_suspects")

    scales = vendor_prb_scales(conn)
    scales.update(config.prb_vendor_scales)
    set_meta(conn, "prb_scales", _json(scales))

    reset_count = 0
    reset_bytes = 0
    rows = conn.execute(
        """
        SELECT r.cell_id, r.ts, r.ingest_seq, r.dl_bytes_total, r.prb_util,
               r.avail_sec, c.vendor
        FROM readings r JOIN cells c ON c.cell_id = r.cell_id
        ORDER BY r.cell_id, r.ts
        """
    )
    current_cell = None
    previous_counter: int | None = None
    batch: list[tuple] = []

    for row in rows:
        if row["cell_id"] != current_cell:
            current_cell = row["cell_id"]
            previous_counter = None
        volume, reset = compute_volume(previous_counter, row["dl_bytes_total"])
        previous_counter = row["dl_bytes_total"]
        if reset:
            reset_count += 1
            reset_bytes += volume
        prb = normalise_prb(row["prb_util"], scales.get(row["vendor"], 1.0))
        batch.append(
            (
                row["cell_id"],
                row["ts"],
                row["ingest_seq"],
                row["dl_bytes_total"],
                volume,
                prb,
                row["avail_sec"],
                1 if row["avail_sec"] == 0 else 0,
            )
        )
        if len(batch) >= 2000:
            conn.executemany(
                """
                INSERT INTO processed_readings(
                    cell_id, ts, ingest_seq, dl_bytes_total, volume_bytes,
                    prb_util, avail_sec, is_down
                ) VALUES(?,?,?,?,?,?,?,?)
                """,
                batch,
            )
            batch = []
    if batch:
        conn.executemany(
            """
            INSERT INTO processed_readings(
                cell_id, ts, ingest_seq, dl_bytes_total, volume_bytes,
                prb_util, avail_sec, is_down
            ) VALUES(?,?,?,?,?,?,?,?)
            """,
            batch,
        )
    conn.execute(
        """
        INSERT INTO traffic_5min(ts, volume_bytes, cells_reporting, prb_avg, down_cells)
        SELECT ts, SUM(volume_bytes), COUNT(*), AVG(prb_util), SUM(is_down)
        FROM processed_readings GROUP BY ts ORDER BY ts
        """
    )

    incident_result = detect_and_store_incidents(conn, config)
    sleeping_result = detect_and_store_sleeping(conn, config)

    audit = _build_audit(conn, scales, reset_count, reset_bytes, incident_result, sleeping_result)
    set_meta(conn, "finalized_at", _utc_now())
    set_meta(conn, "audit", _json(audit))
    set_meta(conn, "detection_config", _json(config.__dict__))
    set_meta(conn, "data_start", audit.get("data_start") or "")
    set_meta(conn, "data_end", audit.get("data_end") or "")

    return {
        "readings_processed": audit["canonical_readings"],
        "total_tb": round(audit["total_bytes"] / GB / 1000, 3),
        "incidents": incident_result,
        "sleeping_suspects": sleeping_result["count"],
        "counter_resets": reset_count,
        "prb_scales": scales,
    }


def _build_audit(conn, scales, reset_count, reset_bytes, incident_result, sleeping_result) -> dict:
    canonical = conn.execute("SELECT COUNT(*) AS n FROM readings").fetchone()["n"]
    cells = conn.execute("SELECT COUNT(*) AS n FROM cells").fetchone()["n"]
    sites = conn.execute("SELECT COUNT(DISTINCT site_id) AS n FROM cells").fetchone()["n"]
    active_cells = conn.execute("SELECT COUNT(*) AS n FROM cells WHERE status='active'").fetchone()["n"]
    decommissioned = cells - active_cells

    total = conn.execute(
        "SELECT COALESCE(SUM(volume_bytes),0) AS b, COALESCE(AVG(prb_util),0) AS prb FROM processed_readings"
    ).fetchone()
    start_end = conn.execute(
        "SELECT MIN(ts) AS start, MAX(ts) AS end, COUNT(DISTINCT ts) AS seen_intervals FROM readings"
    ).fetchone()
    intervals = _grid_intervals(start_end["start"], start_end["end"])

    latest_run = conn.execute(
        "SELECT total_rows, invalid FROM ingest_runs ORDER BY id DESC LIMIT 1"
    ).fetchone()
    invalid = conn.execute("SELECT COUNT(*) AS n FROM ingest_errors").fetchone()["n"]
    cumulative_raw_rows = get_state(conn, "raw_rows_total")
    raw_rows = (
        int(cumulative_raw_rows)
        if cumulative_raw_rows is not None
        else latest_run["total_rows"] if latest_run and latest_run["total_rows"] else canonical + invalid
    )
    duplicates = max(0, raw_rows - canonical - invalid)
    late = conn.execute("SELECT COUNT(*) AS n FROM readings WHERE late=1").fetchone()["n"]

    slots = cells * intervals
    missing = max(0, slots - canonical)
    active_slots = active_cells * intervals
    active_missing = max(0, active_slots - conn.execute(
        "SELECT COUNT(*) AS n FROM readings r JOIN cells c ON c.cell_id=r.cell_id WHERE c.status='active'"
    ).fetchone()["n"])

    by_day = [
        {
            "day": row["day"],
            "bytes": row["bytes"],
            "gb": round(row["bytes"] / GB, 3),
        }
        for row in conn.execute(
            "SELECT substr(ts,1,10) AS day, SUM(volume_bytes) AS bytes FROM processed_readings GROUP BY day ORDER BY day"
        )
    ]
    by_vendor = [
        {
            "vendor": row["vendor"],
            "bytes": row["bytes"],
            "gb": round(row["bytes"] / GB, 3),
            "readings": row["n"],
            "prb_avg": round(row["prb"], 2) if row["prb"] is not None else None,
        }
        for row in conn.execute(
            """
            SELECT c.vendor, SUM(p.volume_bytes) AS bytes, COUNT(*) AS n, AVG(p.prb_util) AS prb
            FROM processed_readings p JOIN cells c ON c.cell_id=p.cell_id
            GROUP BY c.vendor ORDER BY c.vendor
            """
        )
    ]
    busiest = conn.execute(
        "SELECT ts, volume_bytes, prb_avg, cells_reporting FROM traffic_5min ORDER BY volume_bytes DESC LIMIT 1"
    ).fetchone()
    slowest = conn.execute(
        "SELECT ts, volume_bytes FROM traffic_5min ORDER BY volume_bytes ASC LIMIT 1"
    ).fetchone()

    prb_raw = {
        row["vendor"]: {
            "max": row["max"],
            "avg": round(row["avg"], 4) if row["avg"] is not None else None,
            "readings": row["n"],
        }
        for row in conn.execute(
            """
            SELECT c.vendor, MAX(r.prb_util) AS max, AVG(r.prb_util) AS avg, COUNT(*) AS n
            FROM readings r JOIN cells c ON c.cell_id=r.cell_id
            WHERE r.prb_util IS NOT NULL GROUP BY c.vendor ORDER BY c.vendor
            """
        )
    }

    missing_by_day = [
        {
            "day": row["day"],
            "readings": row["n"],
        }
        for row in conn.execute(
            "SELECT substr(ts,1,10) AS day, COUNT(*) AS n FROM readings GROUP BY day ORDER BY day"
        )
    ]

    return {
        "canonical_readings": canonical,
        "raw_rows": raw_rows,
        "duplicates": duplicates,
        "late_rows": late,
        "invalid_rows": invalid,
        "cells": cells,
        "sites": sites,
        "active_cells": active_cells,
        "decommissioned_cells": decommissioned,
        "data_start": start_end["start"],
        "data_end": start_end["end"],
        "intervals": intervals,
        "timestamps_seen": start_end["seen_intervals"],
        "expected_slots_all_cells": slots,
        "missing_slots_all_cells": missing,
        "expected_slots_active_cells": active_slots,
        "missing_slots_active_cells": active_missing,
        "total_bytes": total["b"],
        "total_gb": round(total["b"] / GB, 3),
        "total_tb": round(total["b"] / GB / 1000, 4),
        "prb_avg": round(total["prb"], 2) if total["prb"] is not None else None,
        "prb_raw_by_vendor": prb_raw,
        "prb_scales": scales,
        "by_day": by_day,
        "by_vendor": by_vendor,
        "busiest_interval": dict(busiest) if busiest else None,
        "slowest_interval": dict(slowest) if slowest else None,
        "counter_resets": reset_count,
        "counter_reset_bytes": reset_bytes,
        "readings_by_day": missing_by_day,
        "incidents": incident_result,
        "sleeping_suspects": sleeping_result["count"],
    }


def _utc_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# Re-export pure helpers for tests / callers.
__all__ = ["finalize", "compute_volume", "normalise_prb"]
