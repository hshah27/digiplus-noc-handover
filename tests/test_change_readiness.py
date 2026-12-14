"""Recalculation, configuration history, and checkpoint recovery regressions."""

from __future__ import annotations

import json
import threading
import time

from fastapi.testclient import TestClient

from backend.app import config as runtime_config
from backend.app.api.routes import db as db_dependency
from backend.app.config import DetectionConfig, save_detection_config
from backend.app.database import connect, get_meta, init_schema
from backend.app.ingestion import pipeline
from backend.app.main import app
from backend.app.processing.recalculation_service import recalculate

from .conftest import add_cell, add_raw


def _seed_prb_readings(conn) -> None:
    add_cell(conn, "C1", "S1", vendor="CHARLIE")
    add_raw(conn, "C1", "2026-12-07T10:00:00Z", prb=0.5, counter=100, ingest_seq=1)
    add_raw(conn, "C1", "2026-12-07T10:05:00Z", prb=0.6, counter=200, ingest_seq=2)


def _seed_sleeping_cell(conn) -> None:
    add_cell(conn, "C2", "S2")
    seq = 1
    for day in ("2026-12-07", "2026-12-08"):
        for interval in range(6):
            minute = interval * 5
            timestamp = f"{day}T10:{minute:02d}:00Z"
            counter = (interval if day == "2026-12-07" else 5) * 1_000_000_000
            add_raw(
                conn,
                "C2",
                timestamp,
                prb=10,
                avail=300,
                ingest_seq=seq,
                counter=counter,
            )
            conn.execute(
                "UPDATE readings SET rrc_conn=? WHERE cell_id='C2' AND ts=?",
                (20 if day == "2026-12-07" else 5, timestamp),
            )
            seq += 1

    add_raw(
        conn,
        "C2",
        "2026-12-08T10:30:00Z",
        prb=10,
        avail=150,
        ingest_seq=seq,
        counter=5_000_000_100,
    )
    conn.execute(
        "UPDATE readings SET rrc_conn=2 WHERE cell_id='C2' AND ts='2026-12-08T10:30:00Z'"
    )


def test_recalculate_without_payload_uses_saved_config(db, tmp_path, monkeypatch):
    config_path = tmp_path / "detection_config.json"
    monkeypatch.setattr(runtime_config, "DETECTION_CONFIG_PATH", config_path)
    saved = DetectionConfig(min_down_intervals=4, sleep_min_baseline_mb=75)
    save_detection_config(saved)
    _seed_prb_readings(db)

    response = recalculate(db)

    assert response["config"] == saved.__dict__
    assert response["config_version"] == 1
    assert json.loads(get_meta(db, "detection_config")) == saved.__dict__
    assert db.execute("SELECT COUNT(*) FROM detection_config_versions").fetchone()[0] == 1


def test_overrides_are_validated_persisted_versioned_and_recalculated(db, tmp_path, monkeypatch):
    config_path = tmp_path / "detection_config.json"
    monkeypatch.setattr(runtime_config, "DETECTION_CONFIG_PATH", config_path)
    _seed_prb_readings(db)

    first = recalculate(db)
    second = recalculate(
        db,
        {"min_down_intervals": 4, "prb_vendor_scales": {"CHARLIE": 50}},
    )
    third = recalculate(db)

    saved = json.loads(config_path.read_text(encoding="utf-8"))
    assert first["config_version"] == 1
    assert second["config_version"] == 2
    assert third["config_version"] == 2
    assert saved["min_down_intervals"] == 4
    assert saved["prb_vendor_scales"] == {"CHARLIE": 50}
    assert second["result"]["prb_scales"]["CHARLIE"] == 50
    assert db.execute("SELECT AVG(prb_util) FROM processed_readings").fetchone()[0] == 27.5
    versions = db.execute(
        "SELECT version, config_json FROM detection_config_versions ORDER BY version"
    ).fetchall()
    assert [row["version"] for row in versions] == [1, 2]
    assert json.loads(versions[0]["config_json"])["prb_vendor_scales"] == {}


def test_recalculate_api_accepts_empty_body_and_reports_configuration_versions(
    tmp_path, monkeypatch
):
    config_path = tmp_path / "detection_config.json"
    monkeypatch.setattr(runtime_config, "DETECTION_CONFIG_PATH", config_path)
    api_db = connect(tmp_path / "api.sqlite3")
    init_schema(api_db)
    _seed_prb_readings(api_db)
    _seed_sleeping_cell(api_db)
    saved = DetectionConfig(min_down_intervals=5)
    save_detection_config(saved)

    app.dependency_overrides[db_dependency] = lambda: api_db
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/admin/recalculate",
                json={"min_down_intervals": 6},
            )
            assert response.status_code == 200
            assert response.json()["handover_ref"] == runtime_config.HANDOVER_REF
            assert response.json()["config"]["min_down_intervals"] == 6

            resumed = client.post("/api/admin/recalculate")
            assert resumed.status_code == 200
            assert resumed.json()["config"]["min_down_intervals"] == 6

            sleeping = client.get("/api/sleeping").json()["items"][0]
            assert sleeping["latest_availability_pct"] == 50
            assert sleeping["latest_availability_ts"] == "2026-12-08T10:30:00Z"
            comparison = sleeping["evidence"]["connected_user_comparison"]
            assert comparison["baseline_avg"] == 20
            assert comparison["window_avg"] == 5
            assert comparison["matched_intervals"] == 6

            invalid = client.post("/api/admin/recalculate", json={"sleep_max_gap_minutes": 31})
            assert invalid.status_code == 422
            assert invalid.json()["handover_ref"] == runtime_config.HANDOVER_REF

            invalid_scale = client.post(
                "/api/admin/recalculate",
                json={"prb_vendor_scales": {"CHARLIE": 0}},
            )
            assert invalid_scale.status_code == 422
            assert invalid_scale.json()["handover_ref"] == runtime_config.HANDOVER_REF

            history = client.get("/api/admin/configurations")
            assert history.status_code == 200
            assert history.json()["current_version"] == 1
            assert history.json()["versions"][0]["config"]["min_down_intervals"] == 6
    finally:
        app.dependency_overrides.pop(db_dependency, None)
        api_db.close()


def test_recalculation_rebuilds_incidents_after_threshold_change(db, tmp_path, monkeypatch):
    monkeypatch.setattr(runtime_config, "DETECTION_CONFIG_PATH", tmp_path / "config.json")
    add_cell(db, "C1", "S1")
    for seq, ts in enumerate(
        ("2026-12-07T10:00:00Z", "2026-12-07T10:05:00Z", "2026-12-07T10:10:00Z"),
        start=1,
    ):
        add_raw(db, "C1", ts, avail=0, ingest_seq=seq, counter=seq)

    first = recalculate(db)
    updated = recalculate(db, {"min_down_intervals": 4})

    assert first["result"]["incidents"]["total"] == 1
    assert updated["result"]["incidents"]["total"] == 0
    assert db.execute("SELECT COUNT(*) FROM readings").fetchone()[0] == 3


def test_recalculation_supports_two_to_three_interval_change(db, tmp_path, monkeypatch):
    monkeypatch.setattr(runtime_config, "DETECTION_CONFIG_PATH", tmp_path / "config.json")
    add_cell(db, "C1", "S1")
    add_raw(db, "C1", "2026-12-07T10:00:00Z", avail=0, ingest_seq=1, counter=1)
    add_raw(db, "C1", "2026-12-07T10:05:00Z", avail=0, ingest_seq=2, counter=2)

    baseline = recalculate(db, {"min_down_intervals": 2})
    change_request = recalculate(db, {"min_down_intervals": 3})

    assert baseline["result"]["incidents"]["unplanned"] == 1
    assert change_request["result"]["incidents"]["unplanned"] == 0
    assert change_request["config"]["min_down_intervals"] == 3


def test_recalculation_recomputes_late_reading_and_following_traffic(db, tmp_path, monkeypatch):
    monkeypatch.setattr(runtime_config, "DETECTION_CONFIG_PATH", tmp_path / "config.json")
    add_cell(db, "C1", "S1")
    add_raw(db, "C1", "2026-12-07T10:00:00Z", counter=100, ingest_seq=1)
    add_raw(db, "C1", "2026-12-07T10:05:00Z", counter=200, ingest_seq=2)
    add_raw(db, "C1", "2026-12-07T10:10:00Z", counter=300, ingest_seq=3)
    recalculate(db)

    db.execute(
        "UPDATE readings SET dl_bytes_total=250, ingest_seq=4, late=1 "
        "WHERE cell_id='C1' AND ts='2026-12-07T10:05:00Z'"
    )
    recalculate(db)

    volumes = db.execute(
        "SELECT volume_bytes FROM processed_readings ORDER BY ts"
    ).fetchall()
    traffic = db.execute(
        "SELECT volume_bytes FROM traffic_5min ORDER BY ts"
    ).fetchall()
    assert [row["volume_bytes"] for row in volumes] == [0, 150, 50]
    assert [row["volume_bytes"] for row in traffic] == [0, 150, 50]


def test_checkpoint_restart_is_idempotent_and_database_remains_readable(
    tmp_path, monkeypatch
):
    db_path = tmp_path / "checkpoint.sqlite3"
    csv_path = tmp_path / "feed.csv"
    monkeypatch.setattr(pipeline, "bootstrap_reference_data", lambda *_: None)
    header = "ingest_seq,ts,cell_id,dl_bytes_total,prb_util,rrc_conn,drop_calls,call_attempts,avail_sec\n"

    def row(seq: int) -> str:
        minute = (seq - 1) * 5
        return f"{seq},2026-12-07T10:{minute:02d}:00Z,MH0001-1,{seq * 100},10,1,0,1,300\n"

    csv_path.write_text(header + row(1), encoding="utf-8")
    pipeline.ingest(csv_path, db_path, workers=1, batch_size=1, finalize=False)

    csv_path.write_text(header + "".join(row(seq) for seq in range(1, 13)), encoding="utf-8")
    failures: list[BaseException] = []

    def resume_ingestion() -> None:
        try:
            pipeline.ingest(
                csv_path,
                db_path,
                workers=1,
                batch_size=1,
                speed=6,
                finalize=False,
            )
        except BaseException as exc:
            failures.append(exc)

    worker = threading.Thread(target=resume_ingestion)
    worker.start()
    counts = []
    while worker.is_alive():
        reader = connect(db_path)
        try:
            counts.append(reader.execute("SELECT COUNT(*) FROM readings").fetchone()[0])
        finally:
            reader.close()
        time.sleep(0.05)
    worker.join()

    reader = connect(db_path)
    try:
        final_count = reader.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
        checkpoint = reader.execute(
            "SELECT value FROM ingest_state WHERE key='checkpoint_seq'"
        ).fetchone()["value"]
    finally:
        reader.close()

    assert not failures
    assert counts
    assert final_count == 12
    assert checkpoint == "12"
