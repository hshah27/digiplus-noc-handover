"""Read-only JSON API for the NOC console.

Every response is wrapped by the application middleware with the mandatory
``handover_ref`` top-level field.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Annotated, Generator, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlite3 import Connection

from ..config import HANDOVER_REF, IST_OFFSET_MINUTES, KPI_LATE_CSV, DetectionConfig
from ..database import connect, get_meta, get_state
from ..processing.handover import get_snapshots
from ..processing.recalculation_service import configuration_versions, recalculate as run_recalculation

router = APIRouter(prefix="/api", tags=["noc"])
IST = timezone(timedelta(minutes=IST_OFFSET_MINUTES))
UTC = timezone.utc


def db() -> Generator[Connection, None, None]:
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _iso(value: datetime) -> str:
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _ist(value: str) -> str:
    return _dt(value).astimezone(IST).strftime("%Y-%m-%d %H:%M IST")


def _json_meta(conn: Connection, key: str, default):
    raw = get_meta(conn, key)
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def _audit(conn: Connection) -> dict:
    return _json_meta(conn, "audit", {})


def _data_end(conn: Connection) -> datetime | None:
    audit = _audit(conn)
    if audit.get("data_end"):
        return _dt(audit["data_end"]) + timedelta(minutes=5)
    return None


def _night_window(conn: Connection) -> dict | None:
    """The final local night (20:00–06:00 IST) represented in the feed."""
    end = _data_end(conn)
    if not end:
        return None
    local_end = end.astimezone(IST)
    if local_end.hour < 12:
        night_date = (local_end - timedelta(days=1)).date()
    else:
        night_date = local_end.date()
    start_local = datetime(night_date.year, night_date.month, night_date.day, 20, 0, tzinfo=IST)
    end_local = start_local + timedelta(hours=10)
    audit = _audit(conn)
    data_start = _dt(audit["data_start"]) if audit.get("data_start") else start_local.astimezone(UTC)
    start_utc = max(start_local.astimezone(UTC), data_start)
    end_utc = min(end_local.astimezone(UTC), end)
    return {
        "start_ts": _iso(start_utc),
        "end_ts": _iso(end_utc),
        "start_ist": start_utc.astimezone(IST).strftime("%Y-%m-%d %H:%M IST"),
        "end_ist": end_utc.astimezone(IST).strftime("%Y-%m-%d %H:%M IST"),
        "label": "Final night in feed (20:00–06:00 IST)",
    }


def _incident_dict(row, night: dict | None = None) -> dict:
    try:
        cells = json.loads(row["affected_cells"])
    except (TypeError, ValueError):
        cells = []
    item = {
        "id": row["id"],
        "site_id": row["site_id"],
        "cluster": row["cluster"],
        "start_ts": row["start_ts"],
        "end_ts": row["end_ts"],
        "start_ist": _ist(row["start_ts"]),
        "end_ist": _ist(row["end_ts"]),
        "duration_minutes": row["duration_minutes"],
        "down_cell_intervals": row["down_cell_intervals"],
        "affected_cells": cells,
        "affected_cell_count": row["affected_cell_count"],
        "planned": bool(row["planned"]),
        "classification": "planned" if row["planned"] else "unplanned",
        "ticket": row["ticket"],
        "activity": row["activity"],
        "window_start_utc": row["window_start_utc"],
        "window_end_utc": row["window_end_utc"],
    }
    if night:
        item["in_final_night"] = row["start_ts"] < night["end_ts"] and row["end_ts"] > night["start_ts"]
    else:
        item["in_final_night"] = False
    return item


def _sleeping_dict(row) -> dict:
    try:
        evidence = json.loads(row["evidence_json"])
    except (TypeError, ValueError):
        evidence = {}
    return {
        "id": row["id"],
        "cell_id": row["cell_id"],
        "site_id": row["site_id"],
        "cluster": row["cluster"],
        "vendor": row["vendor"],
        "day": row["day"],
        "start_ts": row["start_ts"],
        "end_ts": row["end_ts"],
        "start_ist": _ist(row["start_ts"]),
        "end_ist": _ist(row["end_ts"]),
        "intervals_zero": row["intervals_zero"],
        "missing_intervals": row["missing_intervals"],
        "availability_pct": row["availability_pct"],
        "baseline_mb": row["baseline_mb"],
        "expected_gb": row["expected_gb"],
        "observed_gb": row["observed_gb"],
        "observed_ratio": row["observed_ratio"],
        "confidence": row["confidence"],
        "latest_availability_pct": evidence.get("latest_availability_pct"),
        "latest_availability_ts": evidence.get("latest_availability_ts"),
        "evidence": evidence,
    }


@router.get("/health")
def health(conn: Connection = Depends(db)):
    audit = _audit(conn)
    return {
        "status": "ok" if audit else "empty",
        "handover_ref": HANDOVER_REF,
        "finalized_at": get_meta(conn, "finalized_at"),
        "readings": audit.get("canonical_readings", 0),
    }


@router.get("/handover")
def handover(conn: Connection = Depends(db)):
    return {"handover_ref": HANDOVER_REF, **get_snapshots(conn)}


@router.get("/handover/change-request-file", include_in_schema=True)
def handover_change_request_file():
    if not KPI_LATE_CSV.is_file():
        raise HTTPException(status_code=404, detail="late KPI supplement not found")
    return FileResponse(
        KPI_LATE_CSV,
        media_type="text/csv",
        filename="kpi_late.csv",
    )


@router.get("/summary")
def summary(conn: Connection = Depends(db)):
    audit = _audit(conn)
    night = _night_window(conn)
    incidents = []
    if audit:
        incidents = [_incident_dict(r, night) for r in conn.execute("SELECT * FROM incidents ORDER BY start_ts")]
    planned = sum(1 for i in incidents if i["planned"])
    unplanned = len(incidents) - planned
    night_items = [i for i in incidents if i["in_final_night"]]
    sleeping = [_sleeping_dict(r) for r in conn.execute("SELECT * FROM sleeping_suspects ORDER BY start_ts")]
    run = conn.execute("SELECT * FROM ingest_runs ORDER BY id DESC LIMIT 1").fetchone()
    config = _json_meta(conn, "detection_config", DetectionConfig().__dict__)

    return {
        "handover_ref": HANDOVER_REF,
        "generated_at": _iso(datetime.now(UTC)),
        "data_window": {
            "start_ts": audit.get("data_start"),
            "end_ts": audit.get("data_end"),
            "intervals": audit.get("intervals", 0),
            "cells": audit.get("cells", 0),
            "sites": audit.get("sites", 0),
            "start_ist": _ist(audit["data_start"]) if audit.get("data_start") else None,
            "end_ist": _ist(audit["data_end"]) if audit.get("data_end") else None,
        },
        "traffic": {
            "total_bytes": audit.get("total_bytes", 0),
            "total_gb": audit.get("total_gb", 0),
            "total_tb": audit.get("total_tb", 0),
            "avg_prb_pct": audit.get("prb_avg"),
            "by_day": audit.get("by_day", []),
            "by_vendor": audit.get("by_vendor", []),
            "busiest_interval": audit.get("busiest_interval"),
            "counter_resets": audit.get("counter_resets", 0),
        },
        "incidents": {
            "total": len(incidents),
            "planned": planned,
            "unplanned": unplanned,
            "single_down_intervals_ignored": audit.get("incidents", {}).get("single_down_intervals_ignored", 0),
            "night": {
                "window": night,
                "total": len(night_items),
                "planned": sum(1 for i in night_items if i["planned"]),
                "unplanned": sum(1 for i in night_items if not i["planned"]),
                "items": night_items,
            },
        },
        "sleeping": {
            "count": len(sleeping),
            "high_confidence": sum(1 for s in sleeping if s["confidence"] == "high"),
            "items": sleeping,
        },
        "quality": {
            "raw_rows": audit.get("raw_rows"),
            "canonical_readings": audit.get("canonical_readings"),
            "duplicates": audit.get("duplicates"),
            "late_rows": audit.get("late_rows"),
            "invalid_rows": audit.get("invalid_rows"),
            "missing_slots_all_cells": audit.get("missing_slots_all_cells"),
            "missing_slots_active_cells": audit.get("missing_slots_active_cells"),
            "expected_slots_all_cells": audit.get("expected_slots_all_cells"),
            "decommissioned_cells": audit.get("decommissioned_cells"),
            "prb_scales": audit.get("prb_scales"),
            "prb_raw_by_vendor": audit.get("prb_raw_by_vendor"),
        },
        "ingest": {
            "run_id": run["id"] if run else None,
            "status": run["status"] if run else "not_started",
            "workers": run["workers"] if run else None,
            "finished_at": run["finished_at"] if run else None,
            "rows_read": run["rows_read"] if run else 0,
            "accepted": run["accepted"] if run else 0,
            "duplicates": run["duplicates"] if run else 0,
            "late": run["late"] if run else 0,
            "checkpoint_seq": int(get_state(conn, "checkpoint_seq", "0") or 0),
        },
        "detection_config": config,
        "detection_config_version": int(get_meta(conn, "detection_config_version", "0") or 0),
        "finalized_at": get_meta(conn, "finalized_at"),
    }


@router.get("/incidents")
def incidents(
    conn: Connection = Depends(db),
    planned: bool | None = None,
    site: str | None = None,
    since: str | None = None,
    until: str | None = None,
    night_only: bool = False,
    limit: int = Query(500, ge=1, le=1000),
):
    night = _night_window(conn)
    clauses = []
    params: list = []
    if planned is not None:
        clauses.append("planned = ?")
        params.append(1 if planned else 0)
    if site:
        clauses.append("site_id = ?")
        params.append(site)
    if since:
        clauses.append("end_ts > ?")
        params.append(since)
    if until:
        clauses.append("start_ts < ?")
        params.append(until)
    if night_only and night:
        clauses.append("start_ts < ? AND end_ts > ?")
        params.extend([night["end_ts"], night["start_ts"]])
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = conn.execute(f"SELECT * FROM incidents {where} ORDER BY start_ts LIMIT ?", (*params, limit)).fetchall()
    items = [_incident_dict(r, night) for r in rows]
    all_rows = conn.execute("SELECT planned FROM incidents").fetchall()
    return {
        "handover_ref": HANDOVER_REF,
        "night_window": night,
        "total": len(items),
        "planned": sum(1 for r in all_rows if r["planned"]),
        "unplanned": sum(1 for r in all_rows if not r["planned"]),
        "items": items,
    }


@router.get("/incidents/{incident_id}")
def incident(incident_id: int, conn: Connection = Depends(db)):
    row = conn.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="incident not found")
    return {"handover_ref": HANDOVER_REF, "item": _incident_dict(row, _night_window(conn))}


@router.get("/sleeping")
def sleeping(conn: Connection = Depends(db)):
    rows = conn.execute("SELECT * FROM sleeping_suspects ORDER BY start_ts").fetchall()
    items = [_sleeping_dict(r) for r in rows]
    config = _json_meta(conn, "detection_config", DetectionConfig().__dict__)
    return {
        "handover_ref": HANDOVER_REF,
        "count": len(items),
        "method": (
            "Sustained zero volume while avail_sec > 0 on the final day, compared with the "
            "same clock-time slots on the previous day. Quiet-at-the-same-time cells are excluded "
            "by the day-1 baseline; missing rows are bridged but reported."
        ),
        "thresholds": config,
        "items": items,
    }


@router.get("/traffic")
def traffic(
    conn: Connection = Depends(db),
    bucket: Literal["5m", "1h", "1d"] = "5m",
):
    if bucket == "5m":
        rows = conn.execute(
            "SELECT ts, volume_bytes, prb_avg, down_cells, cells_reporting FROM traffic_5min ORDER BY ts"
        ).fetchall()
        points = [
            {
                "ts": r["ts"],
                "volume_gb": round(r["volume_bytes"] / 1e9, 4),
                "prb_avg": round(r["prb_avg"], 2) if r["prb_avg"] is not None else None,
                "down_cells": r["down_cells"],
                "cells_reporting": r["cells_reporting"],
            }
            for r in rows
        ]
    elif bucket == "1h":
        rows = conn.execute(
            """
            SELECT substr(ts,1,13)||':00:00Z' AS ts,
                   SUM(volume_bytes) AS volume_bytes,
                   AVG(prb_avg) AS prb_avg,
                   SUM(down_cells) AS down_cells,
                   SUM(cells_reporting) AS cells_reporting
            FROM traffic_5min GROUP BY substr(ts,1,13) ORDER BY ts
            """
        ).fetchall()
        points = [
            {
                "ts": r["ts"],
                "volume_gb": round(r["volume_bytes"] / 1e9, 4),
                "prb_avg": round(r["prb_avg"], 2) if r["prb_avg"] is not None else None,
                "down_cells": r["down_cells"],
                "cells_reporting": r["cells_reporting"],
            }
            for r in rows
        ]
    else:
        rows = conn.execute(
            "SELECT substr(ts,1,10) AS ts, SUM(volume_bytes) AS volume_bytes FROM traffic_5min GROUP BY substr(ts,1,10) ORDER BY ts"
        ).fetchall()
        points = [{"ts": r["ts"], "volume_gb": round(r["volume_bytes"] / 1e9, 4)} for r in rows]
    audit = _audit(conn)
    return {
        "handover_ref": HANDOVER_REF,
        "bucket": bucket,
        "points": points,
        "totals": {
            "total_gb": audit.get("total_gb"),
            "total_tb": audit.get("total_tb"),
            "by_day": audit.get("by_day", []),
            "by_vendor": audit.get("by_vendor", []),
            "busiest_interval": audit.get("busiest_interval"),
        },
    }


@router.get("/cells")
def cells(conn: Connection = Depends(db)):
    rows = conn.execute(
        "SELECT cell_id, site_id, cluster, vendor, band_mhz, status, decommissioned_at FROM cells ORDER BY cluster, site_id, cell_id"
    ).fetchall()
    return {
        "handover_ref": HANDOVER_REF,
        "count": len(rows),
        "items": [dict(r) for r in rows],
        "clusters": sorted({r["cluster"] for r in rows}),
        "sites": sorted({r["site_id"] for r in rows}),
    }


@router.get("/map/meta")
def map_meta(conn: Connection = Depends(db)):
    rows = conn.execute(
        "SELECT cell_id, site_id, cluster, vendor, band_mhz, status FROM cells ORDER BY cluster, site_id, cell_id"
    ).fetchall()
    sites: dict[str, dict] = {}
    for row in rows:
        site = sites.setdefault(
            row["site_id"],
            {"site_id": row["site_id"], "cluster": row["cluster"], "cells": []},
        )
        site["cells"].append(
            {"cell_id": row["cell_id"], "vendor": row["vendor"], "band_mhz": row["band_mhz"], "status": row["status"]}
        )
    sleep_rows = conn.execute(
        "SELECT cell_id, start_ts, end_ts FROM sleeping_suspects ORDER BY start_ts"
    ).fetchall()
    return {
        "handover_ref": HANDOVER_REF,
        "clusters": sorted(sites and {s["cluster"] for s in sites.values()} or []),
        "sites": sorted(sites.values(), key=lambda s: (s["cluster"], s["site_id"])),
        "sleeping_windows": [dict(r) for r in sleep_rows],
    }


@router.get("/map/frame")
def map_frame(conn: Connection = Depends(db), ts: str | None = None):
    audit = _audit(conn)
    if not audit:
        return {"handover_ref": HANDOVER_REF, "ts": ts, "cells": [], "counts": {}}
    if ts is None:
        ts = audit.get("data_end")
    else:
        try:
            ts = _iso(_dt(ts))
        except ValueError:
            raise HTTPException(status_code=400, detail="ts must be ISO-8601")
    prev = _iso(_dt(ts) - timedelta(minutes=5))
    nxt = _iso(_dt(ts) + timedelta(minutes=5))
    if ts == audit.get("data_start"):
        prev = ts

    sleep_windows = conn.execute(
        "SELECT cell_id FROM sleeping_suspects WHERE start_ts <= ? AND end_ts > ?", (ts, ts)
    ).fetchall()
    sleeping = {row["cell_id"] for row in sleep_windows}

    rows = conn.execute(
        """
        SELECT c.cell_id, c.site_id, c.cluster, c.vendor, c.status,
               p.volume_bytes, p.prb_util, p.avail_sec, p.is_down
        FROM cells c
        LEFT JOIN processed_readings p ON p.cell_id = c.cell_id AND p.ts = ?
        ORDER BY c.cluster, c.site_id, c.cell_id
        """,
        (ts,),
    ).fetchall()

    items = []
    counts = {"down": 0, "missing": 0, "sleeping": 0, "idle": 0, "healthy": 0, "decommissioned": 0}
    for row in rows:
        if row["status"] == "decommissioned":
            state = "decommissioned"
        elif row["volume_bytes"] is None:
            state = "missing"
        elif row["cell_id"] in sleeping:
            state = "sleeping"
        elif row["is_down"] == 1:
            state = "down"
        elif row["volume_bytes"] == 0:
            state = "idle"
        else:
            state = "healthy"
        counts[state] += 1
        items.append(
            {
                "cell_id": row["cell_id"],
                "site_id": row["site_id"],
                "cluster": row["cluster"],
                "vendor": row["vendor"],
                "status": row["status"],
                "state": state,
                "volume_mb": round(row["volume_bytes"] / 1e6, 3) if row["volume_bytes"] is not None else None,
                "prb_util": round(row["prb_util"], 2) if row["prb_util"] is not None else None,
                "avail_sec": row["avail_sec"],
            }
        )
    return {
        "handover_ref": HANDOVER_REF,
        "ts": ts,
        "prev_ts": prev,
        "next_ts": nxt,
        "counts": counts,
        "cells": items,
    }


@router.get("/cells/{cell_id}")
def cell_detail(cell_id: str, conn: Connection = Depends(db)):
    meta = conn.execute("SELECT * FROM cells WHERE cell_id=?", (cell_id,)).fetchone()
    if not meta:
        raise HTTPException(status_code=404, detail="cell not found")
    series = conn.execute(
        """
        SELECT ts, volume_bytes, prb_util, avail_sec, is_down
        FROM processed_readings WHERE cell_id=? ORDER BY ts
        """,
        (cell_id,),
    ).fetchall()
    sleeping = conn.execute("SELECT * FROM sleeping_suspects WHERE cell_id=? ORDER BY start_ts", (cell_id,)).fetchall()
    total = sum(r["volume_bytes"] for r in series)
    return {
        "handover_ref": HANDOVER_REF,
        "cell": dict(meta),
        "summary": {
            "readings": len(series),
            "total_gb": round(total / 1e9, 3),
            "down_intervals": sum(1 for r in series if r["is_down"]),
            "avg_prb": round(sum(r["prb_util"] for r in series if r["prb_util"] is not None) / max(1, sum(1 for r in series if r["prb_util"] is not None)), 2),
        },
        "series": [
            {
                "ts": r["ts"],
                "volume_gb": round(r["volume_bytes"] / 1e9, 5),
                "prb_util": round(r["prb_util"], 2) if r["prb_util"] is not None else None,
                "avail_sec": r["avail_sec"],
                "is_down": bool(r["is_down"]),
            }
            for r in series
        ],
        "sleeping_suspects": [_sleeping_dict(r) for r in sleeping],
    }


@router.get("/audit")
def audit(conn: Connection = Depends(db)):
    return {
        "handover_ref": HANDOVER_REF,
        "audit": _audit(conn),
        "dictionary_conflict": {
            "field": "prb_util",
            "stated": "R7 / data dictionary says PRB is a percentage 0–100",
            "observed": "ALPHA and BRAVO are 0–100; all CHARLIE readings are 0–1 (max 0.995)",
            "resolution": "data wins: CHARLIE PRB normalised ×100, per-vendor scales recorded",
        },
        "time_handling": {
            "feed": "ts is UTC (Z)",
            "maintenance": "start_ist/end_ist converted as Asia/Kolkata (UTC+05:30) before matching",
        },
    }


@router.get("/ingest/status")
def ingest_status(conn: Connection = Depends(db)):
    run = conn.execute("SELECT * FROM ingest_runs ORDER BY id DESC LIMIT 1").fetchone()
    return {
        "handover_ref": HANDOVER_REF,
        "run": dict(run) if run else None,
        "checkpoint_seq": int(get_state(conn, "checkpoint_seq", "0") or 0),
        "checkpoint_line": int(get_state(conn, "checkpoint_line", "1") or 1),
        "canonical_readings": conn.execute("SELECT COUNT(*) AS n FROM readings").fetchone()["n"],
        "finalized_at": get_meta(conn, "finalized_at"),
    }


class RecalculateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_down_intervals: int | None = Field(default=None, ge=2, le=288)
    sleep_min_baseline_mb: float | None = Field(
        default=None, ge=0, allow_inf_nan=False
    )
    sleep_min_intervals: int | None = Field(default=None, ge=2, le=288)
    sleep_max_gap_minutes: int | None = Field(default=None, ge=0, le=30)
    sleep_max_traffic_ratio: float | None = Field(
        default=None, ge=0, le=1, allow_inf_nan=False
    )
    sleep_min_availability_pct: float | None = Field(
        default=None, ge=0, le=100, allow_inf_nan=False
    )
    prb_vendor_scales: (
        dict[str, Annotated[float, Field(gt=0, le=100, allow_inf_nan=False)]] | None
    ) = None

    @field_validator("prb_vendor_scales")
    @classmethod
    def validate_prb_vendor_names(cls, scales: dict[str, float] | None) -> dict[str, float] | None:
        if scales is not None and any(not vendor.strip() for vendor in scales):
            raise ValueError("PRB vendor names must not be empty")
        return scales


@router.post("/admin/recalculate")
def recalculate(payload: RecalculateRequest | None = None, conn: Connection = Depends(db)):
    overrides = payload.model_dump(exclude_none=True) if payload else {}
    recalculation = run_recalculation(conn, overrides)
    return {
        "handover_ref": HANDOVER_REF,
        "recalculated": True,
        **recalculation,
        "finalized_at": get_meta(conn, "finalized_at"),
    }


@router.get("/admin/configurations")
def detection_configurations(conn: Connection = Depends(db)):
    versions = configuration_versions(conn)
    return {
        "handover_ref": HANDOVER_REF,
        "current_version": versions[0]["version"] if versions else None,
        "versions": versions,
    }
