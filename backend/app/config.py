"""Runtime configuration for the NOC console.

All paths are resolved from the repository root so the API and the CLI
pipeline can be launched from any working directory.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
STORAGE_DIR = ROOT / "storage"
FRONTEND_DIST = ROOT / "frontend" / "dist"

DB_PATH = Path(os.getenv("NOC_DB_PATH", STORAGE_DIR / "noc.sqlite3"))
CELLS_CSV = Path(os.getenv("NOC_CELLS_CSV", DATA_DIR / "cells.csv"))
KPI_CSV = Path(os.getenv("NOC_KPI_CSV", DATA_DIR / "kpi_5min.csv"))
KPI_LATE_CSV = Path(
    os.getenv("NOC_KPI_LATE_CSV", DATA_DIR / "kpi_late.csv")
)
MAINTENANCE_CSV = Path(os.getenv("NOC_MAINTENANCE_CSV", DATA_DIR / "maintenance.csv"))
DETECTION_CONFIG_PATH = Path(
    os.getenv("NOC_DETECTION_CONFIG", STORAGE_DIR / "detection_config.json")
)

HANDOVER_REF = "NOC-5998"

INTERVAL_SECONDS = 300
INTERVAL_MINUTES = 5
DAY_SECONDS = 86_400
GB = 1_000_000_000

# Maintenance windows are supplied as IST wall-clock times.  India has no DST,
# so a fixed offset is both correct and portable (Windows does not ship the IANA
# tz database by default).
IST_OFFSET_MINUTES = 5 * 60 + 30


@dataclass(frozen=True)
class DetectionConfig:
    # Incidents: R5 requires at least this many consecutive down intervals.
    min_down_intervals: int = 3

    # Sleeping-cell detector.  We deliberately require meaningful baseline
    # traffic so that normally quiet cells (for example cells with a quiet
    # evening pattern every day) are not reported as asleep.
    sleep_min_intervals: int = 6          # 30 minutes
    sleep_max_gap_minutes: int = 10       # bridge at most one missing row
    sleep_min_baseline_mb: float = 50.0    # day-1 median MB / 5min
    sleep_max_traffic_ratio: float = 0.02  # observed / expected
    sleep_min_availability_pct: float = 95.0
    prb_vendor_scales: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not 2 <= self.min_down_intervals <= 288:
            raise ValueError("min_down_intervals must be between 2 and 288")
        if not 2 <= self.sleep_min_intervals <= 288:
            raise ValueError("sleep_min_intervals must be between 2 and 288")
        if not 0 <= self.sleep_max_gap_minutes <= 30:
            raise ValueError("sleep_max_gap_minutes must be between 0 and 30")
        if not math.isfinite(self.sleep_min_baseline_mb) or self.sleep_min_baseline_mb < 0:
            raise ValueError("sleep_min_baseline_mb must be a finite non-negative number")
        if (
            not math.isfinite(self.sleep_max_traffic_ratio)
            or not 0 <= self.sleep_max_traffic_ratio <= 1
        ):
            raise ValueError("sleep_max_traffic_ratio must be between 0 and 1")
        if (
            not math.isfinite(self.sleep_min_availability_pct)
            or not 0 <= self.sleep_min_availability_pct <= 100
        ):
            raise ValueError("sleep_min_availability_pct must be between 0 and 100")
        if any(
            not vendor.strip()
            or not math.isfinite(scale)
            or not 0 < scale <= 100
            for vendor, scale in self.prb_vendor_scales.items()
        ):
            raise ValueError("PRB vendor scales require non-empty names and values in (0, 100]")


def load_detection_config() -> DetectionConfig:
    if not DETECTION_CONFIG_PATH.exists():
        return DetectionConfig()
    try:
        raw = json.loads(DETECTION_CONFIG_PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("detection configuration must be a JSON object")
        defaults = asdict(DetectionConfig())
        defaults.update({k: v for k, v in raw.items() if k in defaults})
        return DetectionConfig(**defaults)
    except (ValueError, TypeError, OSError) as exc:
        raise ValueError(f"unable to load detection configuration: {exc}") from exc


def save_detection_config(config: DetectionConfig) -> None:
    DETECTION_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = DETECTION_CONFIG_PATH.with_suffix(
        DETECTION_CONFIG_PATH.suffix + ".tmp"
    )
    temporary_path.write_text(json.dumps(asdict(config), indent=2), encoding="utf-8")
    temporary_path.replace(DETECTION_CONFIG_PATH)


def ensure_dirs() -> None:
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
