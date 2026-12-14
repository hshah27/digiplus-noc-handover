"""Capture and expose the baseline and change-request handover metrics."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ..config import ROOT, DetectionConfig
from ..database import get_state


def capture_snapshot(
    conn,
    stage: str,
    source: Path | str,
    ingestion: dict,
    config: DetectionConfig | None = None,
) -> dict:
    if stage not in {"baseline", "change-request"}:
        raise ValueError(f"unsupported handover stage: {stage}")
    baseline = conn.execute(
        "SELECT 1 FROM handover_snapshots WHERE stage='baseline'"
    ).fetchone()
    if stage == "change-request" and baseline is None:
        raise ValueError("capture the baseline stage before applying the change request")

    canonical = conn.execute("SELECT COUNT(*) AS n FROM readings").fetchone()["n"]
    total_bytes = conn.execute(
        "SELECT COALESCE(SUM(volume_bytes), 0) AS total FROM processed_readings"
    ).fetchone()["total"]
    unplanned = conn.execute(
        "SELECT COUNT(*) AS n FROM incidents WHERE planned=0"
    ).fetchone()["n"]
    average_prb = conn.execute(
        "SELECT AVG(prb_util) AS average FROM processed_readings"
    ).fetchone()["average"]
    sleeping_cells = [
        row["cell_id"]
        for row in conn.execute(
            "SELECT cell_id FROM sleeping_suspects ORDER BY cell_id"
        )
    ]

    if stage == "baseline":
        answers = {
            "A1": canonical,
            "A2": round(total_bytes / 1_000_000_000, 2),
            "A3": unplanned,
            "A4": round(average_prb, 2) if average_prb is not None else None,
            "A5": sleeping_cells,
        }
        conn.execute("DELETE FROM handover_snapshots WHERE stage='change-request'")
    else:
        answers = {
            "A6": round(total_bytes / 1_000_000_000, 2),
            "A7": unplanned,
        }

    source_path = Path(source).resolve()
    try:
        source_name = source_path.relative_to(ROOT).as_posix()
    except ValueError:
        source_name = source_path.name

    snapshot = {
        "stage": stage,
        "source": source_name,
        "captured_at": _utc_now(),
        "answers": answers,
        "ingestion": {
            "rows_read": ingestion["rows_read"],
            "accepted": ingestion["accepted"],
            "new_intervals": ingestion["new_intervals"],
            "replacements": ingestion["replacements"],
            "duplicates": ingestion["duplicates"],
            "invalid": ingestion["invalid"],
            "late": ingestion["late"],
            "checkpoint_seq": ingestion["last_seq"],
        },
    }
    if config is not None:
        snapshot["detection_config"] = {
            "min_down_intervals": config.min_down_intervals
        }
    conn.execute(
        """
        INSERT INTO handover_snapshots(stage, source, captured_at, snapshot_json)
        VALUES(?, ?, ?, ?)
        ON CONFLICT(stage) DO UPDATE SET
            source=excluded.source,
            captured_at=excluded.captured_at,
            snapshot_json=excluded.snapshot_json
        """,
        (stage, source_name, snapshot["captured_at"], json.dumps(snapshot)),
    )
    conn.commit()
    return snapshot


def get_snapshots(conn) -> dict:
    rows = conn.execute(
        "SELECT stage, snapshot_json FROM handover_snapshots"
    ).fetchall()
    snapshots = {row["stage"]: json.loads(row["snapshot_json"]) for row in rows}
    return {
        "baseline": snapshots.get("baseline"),
        "change_request": snapshots.get("change-request"),
    }


def _utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )
