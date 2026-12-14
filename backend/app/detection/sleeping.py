"""Sleeping-cell detection.

Definition used here
--------------------
A sleeping cell is *available* (``avail_sec > 0``) but records zero traffic for
a sustained window, while the same cell carried real traffic at the same
clock-time on the previous day.  Comparing against the same time of day is what
separates a sleeping cell from a cell that is quiet every day at that hour.

A missing row is not evidence of sleep (R4): small gaps are bridged, and the
availability evidence is reported separately.
"""

from __future__ import annotations

import json
import statistics
from datetime import datetime, timedelta

from ..config import DetectionConfig, GB, INTERVAL_MINUTES


def _dt(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _iso(value: datetime) -> str:
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _slots(start: datetime, end: datetime):
    current = start
    while current < end:
        yield current
        current += timedelta(minutes=INTERVAL_MINUTES)


def detect_and_store_sleeping(conn, config: DetectionConfig | None = None) -> dict:
    config = config or DetectionConfig()
    days = [row["day"] for row in conn.execute(
        "SELECT DISTINCT substr(ts,1,10) AS day FROM readings ORDER BY day"
    )]
    if len(days) < 2:
        return {"count": 0, "candidates": 0, "days": days}
    baseline_day, target_day = days[-2], days[-1]

    rows = conn.execute(
        """
        SELECT p.cell_id, p.ts, p.volume_bytes, p.avail_sec, p.prb_util,
               r.rrc_conn, r.call_attempts, r.drop_calls,
               c.site_id, c.cluster, c.vendor
        FROM processed_readings p
        JOIN cells c ON c.cell_id = p.cell_id
        LEFT JOIN readings r ON r.cell_id = p.cell_id AND r.ts = p.ts
        WHERE c.status = 'active'
        ORDER BY p.cell_id, p.ts
        """
    ).fetchall()

    by_cell: dict[str, dict] = {}
    for row in rows:
        cell = by_cell.setdefault(
            row["cell_id"],
            {
                "site_id": row["site_id"],
                "cluster": row["cluster"],
                "vendor": row["vendor"],
                "day1": [],
                "day2": [],
            },
        )
        cell["latest_ts"] = row["ts"]
        cell["latest_availability_pct"] = row["avail_sec"] / 300 * 100
        if row["ts"].startswith(baseline_day):
            cell["day1"].append(row)
        elif row["ts"].startswith(target_day):
            cell["day2"].append(row)

    candidates = []
    for cell_id, cell in by_cell.items():
        if not cell["day1"] or not cell["day2"]:
            continue
        baseline_by_time = {row["ts"][11:16]: row["volume_bytes"] for row in cell["day1"]}
        baseline_rrc_by_time = {
            row["ts"][11:16]: row["rrc_conn"] for row in cell["day1"]
        }
        # The first row of the target day has no previous counter reading, so
        # its volume is structurally zero (R3).  Exclude it from sleep windows.
        day2 = [row for row in cell["day2"] if not row["ts"].endswith("T00:00:00Z")]
        if not day2:
            continue

        i = 0
        while i < len(day2):
            row = day2[i]
            is_zero = row["volume_bytes"] == 0 and row["avail_sec"] > 0
            if not is_zero:
                i += 1
                continue
            j = i
            while j + 1 < len(day2):
                nxt = day2[j + 1]
                if nxt["volume_bytes"] != 0 or nxt["avail_sec"] == 0:
                    break
                gap = _dt(nxt["ts"]) - _dt(day2[j]["ts"])
                if gap > timedelta(minutes=config.sleep_max_gap_minutes):
                    break
                j += 1
            window = day2[i : j + 1]
            if len(window) >= config.sleep_min_intervals:
                candidate = _evaluate_window(
                    cell_id,
                    cell,
                    window,
                    baseline_by_time,
                    baseline_rrc_by_time,
                    config,
                    target_day,
                    baseline_day,
                )
                if candidate:
                    candidates.append(candidate)
            i = j + 1

    # Keep the strongest window per cell.
    best: dict[str, dict] = {}
    for candidate in candidates:
        previous = best.get(candidate["cell_id"])
        if previous is None or candidate["_score"] > previous["_score"]:
            best[candidate["cell_id"]] = candidate

    results = sorted(best.values(), key=lambda r: (r["start_ts"], r["cell_id"]))
    conn.executemany(
        """
        INSERT INTO sleeping_suspects(
            cell_id, site_id, cluster, vendor, day, start_ts, end_ts,
            intervals_zero, missing_intervals, availability_pct, baseline_mb,
            expected_gb, observed_gb, observed_ratio, confidence, evidence_json
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        [
            (
                r["cell_id"],
                r["site_id"],
                r["cluster"],
                r["vendor"],
                target_day,
                r["start_ts"],
                r["end_ts"],
                r["intervals_zero"],
                r["missing_intervals"],
                r["availability_pct"],
                r["baseline_mb"],
                r["expected_gb"],
                r["observed_gb"],
                r["observed_ratio"],
                r["confidence"],
                json.dumps(r["evidence"], separators=(",", ":")),
            )
            for r in results
        ],
    )
    return {
        "count": len(results),
        "candidates": len(candidates),
        "days": days,
        "baseline_day": baseline_day,
        "target_day": target_day,
        "high_confidence": sum(1 for r in results if r["confidence"] == "high"),
    }


def _evaluate_window(
    cell_id,
    cell,
    window,
    baseline_by_time,
    baseline_rrc_by_time,
    config,
    target_day,
    baseline_day,
):
    start = _dt(window[0]["ts"])
    end = _dt(window[-1]["ts"]) + timedelta(minutes=INTERVAL_MINUTES)
    total_slots = int((end - start).total_seconds() / (INTERVAL_MINUTES * 60))
    missing = max(0, total_slots - len(window))

    baseline_values = []
    baseline_samples = []
    for slot in _slots(start, end):
        key = slot.strftime("%H:%M")
        value = baseline_by_time.get(key)
        if value is not None:
            baseline_values.append(value)
            if len(baseline_samples) < 10:
                baseline_samples.append(
                    {
                        "time": key,
                        "volume_mb": round(value / 1_000_000, 3),
                        "rrc_conn": baseline_rrc_by_time.get(key),
                    }
                )
    if not baseline_values:
        return None
    coverage = len(baseline_values) / max(1, total_slots)
    if coverage < 0.8:
        return None

    baseline_median = statistics.median(baseline_values)
    baseline_mean = statistics.fmean(baseline_values)
    baseline_mb = baseline_median / 1_000_000
    if baseline_mb < config.sleep_min_baseline_mb:
        return None

    expected_bytes = baseline_mean * total_slots
    observed_bytes = sum(row["volume_bytes"] for row in window)
    ratio = observed_bytes / expected_bytes if expected_bytes else 1.0
    if ratio > config.sleep_max_traffic_ratio:
        return None

    avail_values = [row["avail_sec"] for row in window]
    availability = statistics.fmean(avail_values) / 300 * 100
    if availability < config.sleep_min_availability_pct:
        return None

    zero_rows = [row for row in window if row["volume_bytes"] == 0]
    sample = [
        {
            "ts": row["ts"],
            "volume_bytes": row["volume_bytes"],
            "avail_sec": row["avail_sec"],
            "prb_util": round(row["prb_util"], 4) if row["prb_util"] is not None else None,
            "rrc_conn": row["rrc_conn"],
            "call_attempts": row["call_attempts"],
        }
        for row in zero_rows[:8]
    ]
    paired_rrc = [
        (baseline_rrc_by_time.get(row["ts"][11:16]), row["rrc_conn"])
        for row in window
        if baseline_rrc_by_time.get(row["ts"][11:16]) is not None
        and row["rrc_conn"] is not None
    ]
    baseline_rrc_avg = (
        statistics.fmean(baseline for baseline, _ in paired_rrc)
        if paired_rrc
        else None
    )
    window_rrc_avg = (
        statistics.fmean(observed for _, observed in paired_rrc)
        if paired_rrc
        else None
    )
    rrc_change = (
        window_rrc_avg - baseline_rrc_avg
        if baseline_rrc_avg is not None and window_rrc_avg is not None
        else None
    )
    rrc_change_pct = (
        rrc_change / baseline_rrc_avg * 100
        if rrc_change is not None and baseline_rrc_avg
        else None
    )
    connected_user_comparison = {
        "baseline_avg": round(baseline_rrc_avg, 2) if baseline_rrc_avg is not None else None,
        "window_avg": round(window_rrc_avg, 2) if window_rrc_avg is not None else None,
        "change": round(rrc_change, 2) if rrc_change is not None else None,
        "change_pct": round(rrc_change_pct, 1) if rrc_change_pct is not None else None,
        "matched_intervals": len(paired_rrc),
    }
    confidence = (
        "high"
        if len(window) >= 12 and baseline_mb >= 100 and availability >= 99
        else "medium"
    )
    evidence = {
        "method": "same-clock-time day-over-day comparison; zero traffic while available",
        "target_day": target_day,
        "baseline_day": baseline_day,
        "window": {"start": _iso(start), "end": _iso(end)},
        "zero_intervals": len(zero_rows),
        "missing_intervals": missing,
        "baseline_slots_used": len(baseline_values),
        "baseline_coverage_pct": round(coverage * 100, 1),
        "baseline_median_mb": round(baseline_mb, 3),
        "baseline_mean_mb": round(baseline_mean / 1_000_000, 3),
        "expected_gb": round(expected_bytes / GB, 3),
        "observed_gb": round(observed_bytes / GB, 3),
        "observed_ratio": round(ratio, 6),
        "availability_pct": round(availability, 2),
        "baseline_samples": baseline_samples,
        "zero_samples": sample,
        "connected_user_comparison": connected_user_comparison,
        "latest_availability_pct": cell["latest_availability_pct"],
        "latest_availability_ts": cell["latest_ts"],
        "note": (
            f"Flagged for {len(window)} sustained zero-traffic intervals despite "
            f"{availability:.1f}% availability, against a {baseline_mb:.1f} MB "
            "same-time baseline."
        ),
    }
    return {
        "cell_id": cell_id,
        "site_id": cell["site_id"],
        "cluster": cell["cluster"],
        "vendor": cell["vendor"],
        "start_ts": _iso(start),
        "end_ts": _iso(end),
        "intervals_zero": len(zero_rows),
        "missing_intervals": missing,
        "availability_pct": round(availability, 2),
        "baseline_mb": round(baseline_mb, 3),
        "expected_gb": round(expected_bytes / GB, 3),
        "observed_gb": round(observed_bytes / GB, 3),
        "observed_ratio": round(ratio, 6),
        "confidence": confidence,
        "latest_availability_pct": round(cell["latest_availability_pct"], 2),
        "latest_availability_ts": cell["latest_ts"],
        "evidence": evidence,
        "_score": len(zero_rows) * baseline_mb,
    }
