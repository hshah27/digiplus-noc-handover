"""Reference data loading and UTC conversion helpers."""

from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..config import CELLS_CSV, IST_OFFSET_MINUTES, MAINTENANCE_CSV

IST = timezone(timedelta(minutes=IST_OFFSET_MINUTES))
UTC = timezone.utc


def parse_utc(ts: str) -> datetime:
    """Parse the feed's ISO-8601 UTC timestamp (always ends in Z)."""
    value = ts.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def iso_z(value: datetime) -> str:
    return value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def ist_to_utc(value: str) -> str:
    parsed = datetime.strptime(value.strip(), "%Y-%m-%d %H:%M").replace(tzinfo=IST)
    return iso_z(parsed)


def load_cells(path: Path | str = CELLS_CSV) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def load_maintenance(path: Path | str = MAINTENANCE_CSV) -> list[dict]:
    rows: list[dict] = []
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            rows.append(
                {
                    "ticket": row["ticket"].strip(),
                    "site_id": row["site_id"].strip(),
                    "activity": row.get("activity", "").strip(),
                    "start_ist": row["start_ist"].strip(),
                    "end_ist": row["end_ist"].strip(),
                    "start_utc": ist_to_utc(row["start_ist"]),
                    "end_utc": ist_to_utc(row["end_ist"]),
                }
            )
    return rows


def bootstrap_reference_data(conn, cells_path: Path | str = CELLS_CSV, maintenance_path: Path | str = MAINTENANCE_CSV) -> dict:
    """Upsert cells and maintenance windows into SQLite."""
    cells = load_cells(cells_path)
    conn.executemany(
        """
        INSERT INTO cells(cell_id, site_id, cluster, vendor, band_mhz, status, decommissioned_at)
        VALUES(?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(cell_id) DO UPDATE SET
            site_id = excluded.site_id,
            cluster = excluded.cluster,
            vendor = excluded.vendor,
            band_mhz = excluded.band_mhz,
            status = excluded.status,
            decommissioned_at = excluded.decommissioned_at
        """,
        [
            (
                row["cell_id"].strip(),
                row["site_id"].strip(),
                row.get("cluster", "").strip(),
                row["vendor"].strip(),
                int(row["band_mhz"]) if row.get("band_mhz") else None,
                row.get("status", "active").strip() or "active",
                row.get("decommissioned_at", "").strip() or None,
            )
            for row in cells
        ],
    )

    maintenance = load_maintenance(maintenance_path)
    conn.executemany(
        """
        INSERT INTO maintenance_windows(ticket, site_id, activity, start_ist, end_ist, start_utc, end_utc)
        VALUES(?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(ticket) DO UPDATE SET
            site_id = excluded.site_id,
            activity = excluded.activity,
            start_ist = excluded.start_ist,
            end_ist = excluded.end_ist,
            start_utc = excluded.start_utc,
            end_utc = excluded.end_utc
        """,
        [
            (
                row["ticket"],
                row["site_id"],
                row["activity"],
                row["start_ist"],
                row["end_ist"],
                row["start_utc"],
                row["end_utc"],
            )
            for row in maintenance
        ],
    )
    conn.commit()
    return {"cells": len(cells), "maintenance_windows": len(maintenance)}
