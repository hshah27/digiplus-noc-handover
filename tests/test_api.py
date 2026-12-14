"""The API contract: every JSON document carries the handover reference."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app.config import HANDOVER_REF
from backend.app.database import connect
from backend.app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


JSON_ENDPOINTS = [
    "/api/health",
    "/api/handover",
    "/api/summary",
    "/api/incidents",
    "/api/incidents?planned=true",
    "/api/incidents?night_only=true",
    "/api/sleeping",
    "/api/traffic?bucket=5m",
    "/api/traffic?bucket=1h",
    "/api/traffic?bucket=1d",
    "/api/cells",
    "/api/map/meta",
    "/api/map/frame",
    "/api/audit",
    "/api/ingest/status",
    "/api/admin/configurations",
]


@pytest.mark.parametrize("path", JSON_ENDPOINTS)
def test_every_json_document_has_top_level_handover_ref(client, path):
    response = client.get(path)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["handover_ref"] == HANDOVER_REF


def test_openapi_document_is_wrapped_too(client):
    payload = client.get("/openapi.json").json()
    assert payload["handover_ref"] == HANDOVER_REF
    assert "paths" in payload


def test_error_documents_have_handover_ref(client):
    response = client.get("/api/cells/DOES-NOT-EXIST")
    assert response.status_code == 404
    payload = response.json()
    assert payload["handover_ref"] == HANDOVER_REF
    assert payload["detail"] == "cell not found"

    missing = client.get("/api/no-such-endpoint")
    assert missing.status_code == 404
    assert missing.json()["handover_ref"] == HANDOVER_REF


def test_change_request_file_download(client):
    response = client.get("/api/handover/change-request-file")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "filename=\"kpi_late.csv\"" in response.headers["content-disposition"]
    assert response.content.startswith(b"ingest_seq,")


def test_summary_reports_the_audited_result(client):
    summary = client.get("/api/summary").json()
    assert summary["data_window"]["cells"] == 480
    assert summary["data_window"]["sites"] == 160
    assert summary["incidents"]["total"] == 20
    assert summary["incidents"]["planned"] == 6
    assert summary["incidents"]["unplanned"] == 14
    assert summary["incidents"]["single_down_intervals_ignored"] == 16
    assert summary["sleeping"]["count"] == 6
    assert summary["sleeping"]["high_confidence"] == 6
    assert summary["traffic"]["total_bytes"] == 74_834_176_086_527
    assert summary["traffic"]["avg_prb_pct"] == pytest.approx(42.13, abs=0.01)
    assert summary["incidents"]["unplanned"] == 14
    assert summary["quality"]["raw_rows"] == 279_056
    assert summary["quality"]["canonical_readings"] == 273_583
    assert summary["quality"]["duplicates"] == 5_473
    assert summary["quality"]["invalid_rows"] == 0
    assert summary["quality"]["late_rows"] == 32_017
    assert summary["quality"]["prb_scales"] == {"ALPHA": 1.0, "BRAVO": 1.0, "CHARLIE": 100.0}


def test_api_traffic_and_prb_match_independent_raw_reading_calculations(client):
    summary = client.get("/api/summary").json()
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT r.cell_id, r.dl_bytes_total FROM readings r ORDER BY r.cell_id, r.ts"
        ).fetchall()
        total_bytes = 0
        previous_cell = None
        previous_counter = None
        for row in rows:
            if row["cell_id"] != previous_cell:
                previous_cell = row["cell_id"]
                previous_counter = None
            counter = row["dl_bytes_total"]
            if previous_counter is not None:
                total_bytes += counter if counter < previous_counter else counter - previous_counter
            previous_counter = counter

        prb_values = conn.execute(
            """
            SELECT c.vendor, r.prb_util
            FROM readings r JOIN cells c ON c.cell_id=r.cell_id
            WHERE r.prb_util IS NOT NULL
            """
        ).fetchall()
        scales = summary["quality"]["prb_scales"]
        normalized_prb = [
            min(100.0, row["prb_util"] * scales[row["vendor"]])
            for row in prb_values
        ]
    finally:
        conn.close()

    assert total_bytes == summary["traffic"]["total_bytes"]
    assert sum(normalized_prb) / len(normalized_prb) == pytest.approx(
        summary["traffic"]["avg_prb_pct"], abs=0.01
    )


def test_incidents_filter_and_detail(client):
    planned = client.get("/api/incidents?planned=true").json()
    assert planned["items"]
    assert all(item["planned"] for item in planned["items"])

    incident_id = planned["items"][0]["id"]
    detail = client.get(f"/api/incidents/{incident_id}").json()
    assert detail["item"]["id"] == incident_id
    assert detail["item"]["start_ist"].endswith("IST")


def test_map_frame_covers_all_cells(client):
    frame = client.get("/api/map/frame").json()
    assert len(frame["cells"]) == 480
    assert sum(frame["counts"].values()) == 480
    cell = frame["cells"][0]
    assert {"cell_id", "site_id", "cluster", "vendor", "state"} <= set(cell)
    summary = client.get("/api/summary").json()
    traffic = client.get("/api/traffic?bucket=5m").json()
    assert sum(point["volume_gb"] for point in traffic["points"]) == pytest.approx(
        summary["traffic"]["total_gb"], abs=0.1
    )


def test_cell_detail_contains_series_and_sleep_evidence(client):
    sleeping = client.get("/api/sleeping").json()["items"][0]
    detail = client.get(f"/api/cells/{sleeping['cell_id']}").json()

    assert detail["cell"]["cell_id"] == sleeping["cell_id"]
    assert detail["summary"]["readings"] > 0
    assert len(detail["series"]) == detail["summary"]["readings"]
    assert detail["sleeping_suspects"]
    evidence = detail["sleeping_suspects"][0]["evidence"]
    assert evidence["baseline_day"] < evidence["target_day"]
