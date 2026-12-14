"""Rule R4–R6 incident detection and site-level merging."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta

from ..config import DetectionConfig, INTERVAL_MINUTES

RUN_GAP = timedelta(minutes=INTERVAL_MINUTES)


def _dt(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _iso(value: datetime) -> str:
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def detect_and_store_incidents(conn, config: DetectionConfig | None = None) -> dict:
    config = config or DetectionConfig()
    min_len = config.min_down_intervals

    rows = conn.execute(
        """
        SELECT p.cell_id, p.ts, c.site_id, c.cluster, c.status, c.decommissioned_at
        FROM processed_readings p
        JOIN cells c ON c.cell_id = p.cell_id
        WHERE p.is_down = 1
        ORDER BY p.cell_id, p.ts
        """
    ).fetchall()

    runs: list[dict] = []
    single_down_intervals = 0
    current: dict | None = None
    previous_cell = None
    previous_ts: datetime | None = None

    for row in rows:
        ts = _dt(row["ts"])
        # Silence after decommissioning is expected, not an outage.
        if row["status"] == "decommissioned" and row["decommissioned_at"]:
            if ts >= _dt(row["decommissioned_at"]):
                continue
        if row["cell_id"] != previous_cell:
            if current:
                runs.append(current)
            current = None
            previous_ts = None
            previous_cell = row["cell_id"]
        if current and previous_ts and ts - previous_ts == RUN_GAP:
            current["end"] = ts + RUN_GAP
            current["intervals"] += 1
        else:
            if current:
                runs.append(current)
            current = {
                "cell_id": row["cell_id"],
                "site_id": row["site_id"],
                "cluster": row["cluster"],
                "start": ts,
                "end": ts + RUN_GAP,
                "intervals": 1,
            }
        previous_ts = ts
    if current:
        runs.append(current)

    # R5: a single red interval is not an incident.
    qualifying = [run for run in runs if run["intervals"] >= min_len]
    single_down_intervals = sum(run["intervals"] for run in runs if run["intervals"] < min_len)

    # R5: runs on the same site that overlap in time become one incident.
    by_site: dict[str, list[dict]] = defaultdict(list)
    for run in qualifying:
        by_site[run["site_id"]].append(run)

    merged: list[dict] = []
    for site_id, site_runs in by_site.items():
        site_runs.sort(key=lambda r: (r["start"], r["end"]))
        current = None
        for run in site_runs:
            if current and run["start"] < current["end"]:
                current["end"] = max(current["end"], run["end"])
                current["cells"].add(run["cell_id"])
                current["intervals"] += run["intervals"]
                current["cluster"] = current.get("cluster") or run["cluster"]
            else:
                if current:
                    merged.append(current)
                current = {
                    "site_id": site_id,
                    "cluster": run["cluster"],
                    "start": run["start"],
                    "end": run["end"],
                    "cells": {run["cell_id"]},
                    "intervals": run["intervals"],
                }
        if current:
            merged.append(current)

    windows = conn.execute(
        "SELECT ticket, site_id, activity, start_utc, end_utc FROM maintenance_windows ORDER BY start_utc"
    ).fetchall()
    window_by_site: dict[str, list] = defaultdict(list)
    for window in windows:
        window_by_site[window["site_id"]].append(window)

    merged.sort(key=lambda i: (i["start"], i["site_id"]))
    planned_count = 0
    unplanned_count = 0
    records = []
    for incident in merged:
        planned = False
        ticket = activity = win_start = win_end = None
        for window in window_by_site.get(incident["site_id"], []):
            if incident["start"] >= _dt(window["start_utc"]) and incident["end"] <= _dt(window["end_utc"]):
                planned = True
                ticket = window["ticket"]
                activity = window["activity"]
                win_start = window["start_utc"]
                win_end = window["end_utc"]
                break
        if planned:
            planned_count += 1
        else:
            unplanned_count += 1
        records.append(
            {
                "site_id": incident["site_id"],
                "cluster": incident["cluster"],
                "start_ts": _iso(incident["start"]),
                "end_ts": _iso(incident["end"]),
                "duration_minutes": int((incident["end"] - incident["start"]).total_seconds() / 60),
                "down_cell_intervals": incident["intervals"],
                "affected_cells": sorted(incident["cells"]),
                "planned": planned,
                "ticket": ticket,
                "activity": activity,
                "window_start_utc": win_start,
                "window_end_utc": win_end,
            }
        )

    conn.executemany(
        """
        INSERT INTO incidents(
            site_id, cluster, start_ts, end_ts, duration_minutes,
            down_cell_intervals, affected_cells, affected_cell_count,
            planned, ticket, activity, window_start_utc, window_end_utc
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        [
            (
                r["site_id"],
                r["cluster"],
                r["start_ts"],
                r["end_ts"],
                r["duration_minutes"],
                r["down_cell_intervals"],
                json.dumps(r["affected_cells"]),
                len(r["affected_cells"]),
                1 if r["planned"] else 0,
                r["ticket"],
                r["activity"],
                r["window_start_utc"],
                r["window_end_utc"],
            )
            for r in records
        ],
    )
    return {
        "total": len(records),
        "planned": planned_count,
        "unplanned": unplanned_count,
        "single_down_intervals_ignored": single_down_intervals,
        "cell_down_runs": len(runs),
        "qualifying_cell_runs": len(qualifying),
    }
