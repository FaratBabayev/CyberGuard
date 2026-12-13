"""Tests for the incident, analysis-history and dashboard endpoints (Phase 6).

The sample files are uploaded through POST /api/v1/analyses first, so every count comes from the
database. Expected numbers are taken from samples/README.md. These tests use TEST_DATABASE_URL.
"""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from backend.tests.auth_helpers import offline_user, sign_in
from database.init_db import apply_schema

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
UNUSED_DATABASE_URL = "postgresql://unused@127.0.0.1:1/cyberguard_test"
SAMPLE_NAMES = ["auth_sample.log", "app_error_sample.log", "web_access_sample.log",
                "mixed_with_invalid_lines.log"]
SEVERITIES = ["Low", "Medium", "High", "Critical"]
STATUSES = ["Open", "Investigating", "Resolved"]


@pytest.fixture
def db_url(empty_test_schema: str) -> str:
    apply_schema(empty_test_schema)
    return empty_test_schema


def _client(tmp_path: Path, database_url: str) -> TestClient:
    settings = Settings(database_url=database_url, log_dir=tmp_path / "logs",
                        upload_dir=tmp_path / "tmp")
    if database_url == UNUSED_DATABASE_URL:  # no database: sign-in cannot work, use a fixed user
        return TestClient(offline_user(create_app(settings)))
    return sign_in(TestClient(create_app(settings)), "analyst")


def _upload(client: TestClient, path: Path) -> int:
    response = client.post("/api/v1/analyses",
                           files={"file": (path.name, path.read_bytes(), "text/plain")})
    assert response.status_code == 201, response.text
    return response.json()["data"]["analysisId"]


@pytest.fixture
def populated(db_url: str, tmp_path: Path):
    """All four sample files uploaded. Returns (client, {file name: analysis ID})."""
    client = _client(tmp_path, db_url)
    ids = {name: _upload(client, SAMPLES / name) for name in SAMPLE_NAMES}
    return client, ids


@pytest.fixture
def empty_client(db_url: str, tmp_path: Path) -> TestClient:
    return _client(tmp_path, db_url)


def _incidents(client, **params):
    return client.get("/api/v1/incidents", params=params)


def _first_incident_id(client) -> int:
    return client.get("/api/v1/incidents", params={"severity": "Critical"}).json()["data"][0]["id"]


# --- GET /api/v1/incidents: list, filters, pagination ---

def test_list_incidents_returns_all_newest_first(populated):
    client, ids = populated
    body = _incidents(client).json()

    assert body["success"] is True
    assert body["meta"] == {"total": 5, "page": 1, "limit": 20, "totalPages": 1}
    assert len(body["data"]) == 5
    created = [item["createdAt"] for item in body["data"]]
    assert created == sorted(created, reverse=True)
    # The web upload was the last one with incidents, so its incident is newest.
    assert body["data"][0]["analysisId"] == ids["web_access_sample.log"]


@pytest.mark.parametrize("severity, expected", [("Low", 3), ("Critical", 2), ("Medium", 0), ("High", 0)])
def test_filter_by_severity(populated, severity, expected):
    client, _ = populated
    body = _incidents(client, severity=severity).json()
    assert body["meta"]["total"] == expected
    assert all(item["severity"] == severity for item in body["data"])


def test_filter_by_status(populated):
    client, _ = populated
    assert _incidents(client, status="Open").json()["meta"]["total"] == 5
    assert _incidents(client, status="Resolved").json()["meta"]["total"] == 0


def test_filter_by_analysis_id(populated):
    client, ids = populated
    body = _incidents(client, analysisId=ids["app_error_sample.log"]).json()
    assert body["meta"]["total"] == 1
    assert body["data"][0]["incidentType"] == "REPEATED_APP_ERROR"


def test_filter_combination(populated):
    client, ids = populated
    body = _incidents(client, severity="Low", status="Open", analysisId=ids["auth_sample.log"]).json()
    assert body["meta"]["total"] == 1
    assert body["data"][0]["incidentType"] == "FAILED_LOGIN_BURST"
    assert body["data"][0]["sourceIp"] == "198.51.100.23"


def test_filter_combination_with_no_match_returns_empty_list(populated):
    client, ids = populated
    body = _incidents(client, severity="Critical", analysisId=ids["app_error_sample.log"]).json()
    assert body["data"] == [] and body["meta"]["total"] == 0


def test_pagination_pages_through_all_items(populated):
    client, _ = populated
    first = _incidents(client, limit=2, page=1).json()
    second = _incidents(client, limit=2, page=2).json()
    third = _incidents(client, limit=2, page=3).json()

    assert first["meta"] == {"total": 5, "page": 1, "limit": 2, "totalPages": 3}
    assert len(first["data"]) == 2 and len(second["data"]) == 2 and len(third["data"]) == 1
    ids = [item["id"] for page in (first, second, third) for item in page["data"]]
    assert len(set(ids)) == 5


def test_page_beyond_the_end_returns_empty_list(populated):
    client, _ = populated
    body = _incidents(client, limit=2, page=10).json()
    assert body["success"] is True
    assert body["data"] == []
    assert body["meta"]["total"] == 5 and body["meta"]["totalPages"] == 3


def test_empty_database_lists_no_incidents(empty_client):
    body = _incidents(empty_client).json()
    assert body["data"] == [] and body["meta"]["total"] == 0 and body["meta"]["totalPages"] == 0


@pytest.mark.parametrize("params, field", [
    ({"severity": "Severe"}, "severity"),
    ({"status": "Closed"}, "status"),
    ({"analysisId": "abc"}, "analysisId"),
    ({"analysisId": 0}, "analysisId"),
    ({"page": 0}, "page"),
    ({"limit": 101}, "limit"),
    ({"limit": 0}, "limit"),
])
def test_invalid_filter_or_pagination_names_the_field(populated, params, field):
    client, _ = populated
    response = _incidents(client, **params)

    assert response.status_code == 400
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert any(detail["field"] == field for detail in body["error"]["details"])


# --- GET /api/v1/incidents/{id}: detail and evidence ---

def test_incident_detail_has_peak_and_evidence_counts(populated):
    client, _ = populated
    incident_id = _first_incident_id(client)
    body = client.get(f"/api/v1/incidents/{incident_id}").json()["data"]

    assert body["id"] == incident_id
    assert body["severity"] == "Critical"
    assert body["peakCount"] == 52
    assert body["evidenceCount"] == 52
    assert len(body["evidence"]) == 52  # fewer than the 100 default, so all are returned
    assert body["evidencePagination"]["total"] == 52
    assert body["summary"]["rule"] == "FR-06a"
    assert body["evidence"][0]["isSuspicious"] is True


def test_incident_evidence_keeps_usernames_for_local_use(populated):
    client, _ = populated
    incidents = client.get("/api/v1/incidents", params={"severity": "Low", "analysisId": populated[1]["auth_sample.log"]}).json()["data"]
    detail = client.get(f"/api/v1/incidents/{incidents[0]['id']}").json()["data"]
    assert {event["username"] for event in detail["evidence"]} >= {"alice"}


def test_evidence_is_paged_and_capped_at_100_by_default(db_url: str, tmp_path: Path):
    client = _client(tmp_path, db_url)
    burst = "".join(f"Jan 10 10:00:01 web01 sshd[1]: Failed password for alice from 203.0.113.9 port {i} ssh2\n"
                    for i in range(200)).encode()
    client.post("/api/v1/analyses", files={"file": ("burst.log", burst, "text/plain")})
    incident_id = _first_incident_id(client)

    default = client.get(f"/api/v1/incidents/{incident_id}").json()["data"]
    assert default["peakCount"] == 200 and default["evidenceCount"] == 200
    assert len(default["evidence"]) == 100
    assert default["evidencePagination"] == {"total": 200, "page": 1, "limit": 100, "totalPages": 2}

    second_page = client.get(f"/api/v1/incidents/{incident_id}",
                             params={"evidencePage": 2, "evidenceLimit": 100}).json()["data"]
    assert len(second_page["evidence"]) == 100
    assert second_page["evidence"][0]["lineNumber"] == 101

    small = client.get(f"/api/v1/incidents/{incident_id}",
                       params={"evidenceLimit": 10, "evidencePage": 50}).json()["data"]
    assert small["evidence"] == []
    assert small["evidencePagination"]["total"] == 200


def test_incident_detail_unknown_id_is_404(populated):
    client, _ = populated
    response = client.get("/api/v1/incidents/999999")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize("path", ["/api/v1/incidents/abc", "/api/v1/incidents/0"])
def test_incident_detail_invalid_id_is_400(populated, path):
    client, _ = populated
    response = client.get(path)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


# --- PATCH /api/v1/incidents/{id}/status ---

def test_status_update_persists_and_changes_updated_at(populated):
    client, _ = populated
    incident_id = _first_incident_id(client)
    before = client.get(f"/api/v1/incidents/{incident_id}").json()["data"]

    response = client.patch(f"/api/v1/incidents/{incident_id}/status", json={"status": "Investigating"})

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "Investigating"
    assert data["updatedAt"] != before["updatedAt"]
    assert data["updatedAt"] >= before["createdAt"]

    after = client.get(f"/api/v1/incidents/{incident_id}").json()["data"]
    assert after["status"] == "Investigating"
    assert after["updatedAt"] == data["updatedAt"]


def test_status_update_is_reflected_in_filters_and_dashboard(populated):
    client, _ = populated
    incident_id = _first_incident_id(client)
    client.patch(f"/api/v1/incidents/{incident_id}/status", json={"status": "Resolved"})

    assert _incidents(client, status="Resolved").json()["meta"]["total"] == 1
    stats = client.get("/api/v1/dashboard/stats").json()["data"]
    assert stats["incidentsByStatus"] == {"Open": 4, "Investigating": 0, "Resolved": 1}


@pytest.mark.parametrize("body", [{"status": "Closed"}, {"status": "open"}, {}, {"state": "Open"}])
def test_status_update_rejects_invalid_value(populated, body):
    client, _ = populated
    incident_id = _first_incident_id(client)
    response = client.patch(f"/api/v1/incidents/{incident_id}/status", json=body)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert response.json()["error"]["details"][0]["field"] == "status"


@pytest.mark.parametrize("raw", [b"not json", b"[]", b'"Open"'])
def test_status_update_rejects_bad_body(populated, raw):
    client, _ = populated
    incident_id = _first_incident_id(client)
    response = client.patch(f"/api/v1/incidents/{incident_id}/status", content=raw,
                            headers={"Content-Type": "application/json"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_status_update_unknown_incident_is_404(populated):
    client, _ = populated
    response = client.patch("/api/v1/incidents/999999/status", json={"status": "Open"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_no_delete_or_create_endpoints_for_incidents(populated):
    client, _ = populated
    incident_id = _first_incident_id(client)
    assert client.delete(f"/api/v1/incidents/{incident_id}").status_code == 405
    assert client.post("/api/v1/incidents", json={"status": "Open"}).status_code == 405


# --- Analysis history (FR-17) ---

def test_list_analyses_newest_first_with_counts(populated):
    client, ids = populated
    body = client.get("/api/v1/analyses").json()

    assert body["meta"]["total"] == 4
    assert [item["id"] for item in body["data"]] == sorted(ids.values(), reverse=True)

    auth = next(item for item in body["data"] if item["id"] == ids["auth_sample.log"])
    assert auth["parsedEvents"] == 74
    assert auth["skippedLines"] == 0
    assert auth["suspiciousEvents"] == 59
    assert auth["incidentCount"] == 3
    assert auth["incidentCounts"] == {"Low": 1, "Medium": 0, "High": 0, "Critical": 2}

    mixed = next(item for item in body["data"] if item["id"] == ids["mixed_with_invalid_lines.log"])
    assert mixed["parsedEvents"] == 6 and mixed["skippedLines"] == 6
    assert mixed["incidentCount"] == 0 and mixed["suspiciousEvents"] == 0
    assert mixed["incidentCounts"] == {"Low": 0, "Medium": 0, "High": 0, "Critical": 0}


def test_list_analyses_is_paginated(populated):
    client, _ = populated
    page = client.get("/api/v1/analyses", params={"limit": 1, "page": 2}).json()
    assert len(page["data"]) == 1
    assert page["meta"] == {"total": 4, "page": 2, "limit": 1, "totalPages": 4}
    assert client.get("/api/v1/analyses", params={"page": 9}).json()["data"] == []


def test_analysis_detail_has_summary_and_incidents(populated):
    client, ids = populated
    body = client.get(f"/api/v1/analyses/{ids['auth_sample.log']}").json()["data"]

    assert body["analysis"]["id"] == ids["auth_sample.log"]
    assert body["analysis"]["originalFilename"] == "auth_sample.log"
    assert body["analysis"]["incidentCount"] == 3
    assert len(body["incidents"]) == 3
    assert body["incidentPagination"]["total"] == 3
    assert {item["analysisId"] for item in body["incidents"]} == {ids["auth_sample.log"]}


def test_analysis_detail_unknown_or_invalid_id(populated):
    client, _ = populated
    assert client.get("/api/v1/analyses/999999").status_code == 404
    response = client.get("/api/v1/analyses/abc")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


# --- Dashboard (FR-12) ---

def test_dashboard_numbers_match_the_sample_files(populated):
    client, ids = populated
    data = client.get("/api/v1/dashboard/stats").json()["data"]

    # 74 + 21 + 26 + 6 parsed events; 59 + 6 + 5 + 0 suspicious events
    assert data["totalParsedEvents"] == 127
    assert data["suspiciousEvents"] == 70
    assert data["incidentsBySeverity"] == {"Low": 3, "Medium": 0, "High": 0, "Critical": 2}
    assert data["incidentsByStatus"] == {"Open": 5, "Investigating": 0, "Resolved": 0}
    assert len(data["recentAnalyses"]) == 4
    assert data["recentAnalyses"][0]["id"] == ids["mixed_with_invalid_lines.log"]


def test_dashboard_for_one_analysis(populated):
    client, ids = populated
    data = client.get("/api/v1/dashboard/stats", params={"analysisId": ids["auth_sample.log"]}).json()["data"]

    assert data["totalParsedEvents"] == 74
    assert data["suspiciousEvents"] == 59
    assert data["incidentsBySeverity"] == {"Low": 1, "Medium": 0, "High": 0, "Critical": 2}
    assert [item["id"] for item in data["recentAnalyses"]] == [ids["auth_sample.log"]]


def test_dashboard_recent_analyses_is_limited_to_five(db_url: str, tmp_path: Path):
    client = _client(tmp_path, db_url)
    for _ in range(6):
        _upload(client, SAMPLES / "mixed_with_invalid_lines.log")
    data = client.get("/api/v1/dashboard/stats").json()["data"]
    assert len(data["recentAnalyses"]) == 5


def test_dashboard_unknown_analysis_is_404(populated):
    client, _ = populated
    response = client.get("/api/v1/dashboard/stats", params={"analysisId": 999999})
    assert response.status_code == 404


def test_dashboard_empty_database_returns_zeros_not_errors(empty_client):
    response = empty_client.get("/api/v1/dashboard/stats")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data == {
        "totalParsedEvents": 0,
        "suspiciousEvents": 0,
        "incidentsBySeverity": {"Low": 0, "Medium": 0, "High": 0, "Critical": 0},
        "incidentsByStatus": {"Open": 0, "Investigating": 0, "Resolved": 0},
        "recentAnalyses": [],
    }


def test_database_unavailable_returns_503_for_queries(tmp_path: Path):
    client = _client(tmp_path, UNUSED_DATABASE_URL)
    for path in ["/api/v1/incidents", "/api/v1/analyses", "/api/v1/dashboard/stats"]:
        response = client.get(path)
        assert response.status_code == 503, path
        assert response.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
