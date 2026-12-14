"""Configuration-aware recalculation and configuration version history."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Mapping

from .. import config as runtime_config
from ..config import DetectionConfig, load_detection_config, save_detection_config
from ..database import get_meta, set_meta
from .calculations import finalize


def _config_from_json(raw: str) -> DetectionConfig:
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("stored detection configuration must be a JSON object")
    defaults = asdict(DetectionConfig())
    defaults.update({key: item for key, item in value.items() if key in defaults})
    return DetectionConfig(**defaults)


def _saved_config(conn) -> DetectionConfig:
    if runtime_config.DETECTION_CONFIG_PATH.exists():
        return load_detection_config()
    stored = get_meta(conn, "detection_config")
    if stored:
        try:
            return _config_from_json(stored)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"unable to load saved detection configuration: {exc}") from exc
    return DetectionConfig()


def _config_json(config: DetectionConfig) -> str:
    return json.dumps(asdict(config), sort_keys=True, separators=(",", ":"))


def _record_version(conn, config: DetectionConfig, previous_config: str | None) -> int:
    latest = conn.execute(
        "SELECT version, config_json FROM detection_config_versions ORDER BY version DESC LIMIT 1"
    ).fetchone()
    if latest is None and previous_config:
        previous = _config_from_json(previous_config)
        previous_json = _config_json(previous)
        if previous_json != _config_json(config):
            conn.execute(
                "INSERT INTO detection_config_versions(version, config_json, created_at) "
                "VALUES(1, ?, ?)",
                (previous_json, _utc_now()),
            )
            latest = conn.execute(
                "SELECT version, config_json FROM detection_config_versions WHERE version=1"
            ).fetchone()

    serialized = _config_json(config)
    if latest and latest["config_json"] == serialized:
        return int(latest["version"])

    version = int(latest["version"]) + 1 if latest else 1
    conn.execute(
        "INSERT INTO detection_config_versions(version, config_json, created_at) "
        "VALUES(?, ?, ?)",
        (version, serialized, _utc_now()),
    )
    return version


def recalculate(conn, overrides: Mapping[str, object] | None = None) -> dict:
    """Validate, persist and apply configuration before returning derived results."""
    previous_config = get_meta(conn, "detection_config")
    config = _saved_config(conn)
    if overrides:
        config = DetectionConfig(**{**asdict(config), **overrides})

    result = finalize(conn, config)
    if overrides:
        save_detection_config(config)

    version = _record_version(conn, config, previous_config)
    set_meta(conn, "detection_config_version", str(version))
    conn.commit()
    return {"config": asdict(config), "config_version": version, "result": result}


def configuration_versions(conn) -> list[dict]:
    versions = conn.execute(
        "SELECT version, config_json, created_at FROM detection_config_versions "
        "ORDER BY version DESC"
    ).fetchall()
    return [
        {
            "version": row["version"],
            "config": json.loads(row["config_json"]),
            "created_at": row["created_at"],
        }
        for row in versions
    ]


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
