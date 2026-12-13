"""End-to-end integration tests (Phase 8).

Each test follows the same steps a user takes in the dashboard: upload a file, read the
statistics, open the incident list and details, change a status, open the history.
The requests are the ones frontend/js/api.js sends, and the "contract" tests check that
every field the pages read is really in the API response, so the frontend and backend
cannot drift apart silently. These tests use TEST_DATABASE_URL.
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from backend.tests.auth_helpers import sign_in
from database.init_db import apply_schema

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
SEVERITIES = ["Low", "Medium", "High", "Critical"]
STATUSES = ["Open", "Investigating", "Resolved"]

# Fields each page reads (keep in sync with frontend/js/*.js).
UPLOAD_FIELDS = {"analysisId", "totalLines", "parsedEvents", "skippedLines", "skippedLineNumbers",
                 "suspiciousEvents", "incidentCount", "incidentCounts", "criticalIncidentIds"}
STATS_FIELDS = {"totalParsedEvents", "suspiciousEvents", "incidentsBySeverity", "incidentsByStatus",
                "recentAnalyses"}
RECENT_ANALYSIS_FIELDS = {"id", "originalFilename", "parsedEvents", "incidentCount", "createdAt"}
INCIDENT_LIST_FIELDS = {"id", "severity", "incidentType", "title", "status", "peakCount",
                        "analysisId", "createdAt"}
INCIDENT_DETAIL_FIELDS = INCIDENT_LIST_FIELDS | {
    "sourceIp", "endpoint", "component", "normalizedMessage", "evidenceCount", "windowStart",
    "windowEnd", "summary", "updatedAt", "evidence", "evidencePagination"}
EVIDENCE_FIELDS = {"lineNumber", "occurredAt", "eventType", "outcome", "username", "sourceIp",
                   "endpoint", "httpMethod", "httpStatus", "component", "message"}
ANALYSIS_LIST_FIELDS = {"id", "originalFilename", "createdAt", "parsedEvents", "skippedLines",
                        "suspiciousEvents", "incidentCounts"}
ANALYSIS_DETAIL_FIELDS = {"id", "originalFilename", "createdAt", "sizeBytes", "status", "totalLines",
                          "parsedEvents", "skippedLines", "suspiciousEvents", "incidentCount"}
PAGINATION_FIELDS = {"page", "totalPages", "total"}


@pytest.fixture
def client(empty_test_schema: str, tmp_path: Path) -> TestClient:
    apply_schema(empty_test_schema)
    settings = Settings(database_url=empty_test_schema, log_dir=tmp_path / "logs",
                        upload_dir=tmp_path / "uploads")
    test_client = sign_in(TestClient(create_app(settings)), "analyst")
    test_client.upload_dir = tmp_path / "uploads"  # used to check temp files are removed
    return test_client


def upload(client: TestClient, name: str) -> dict:
    path = SAMPLES / name
    response = client.post("/api/v1/analyses", files={"file": (path.name, path.read_bytes(), "text/plain")})
    assert response.status_code == 201, response.text
    return response.json()["data"]


def data(response) -> dict:
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["success"] is True
    return body["data"]


def missing(fields: set, item: dict) -> set:
    return fields - set(item)


# --- User journeys ---

def test_upload_then_dashboard_list_details_and_status_change(client: TestClient):
    # 1. Dashboard page loads (served by the same server as the API).
    assert client.get("/").status_code == 200

    # 2. Upload auth_sample.log, as upload.js does.
    result = upload(client, "auth_sample.log")
    assert result["parsedEvents"] == 74
    assert result["incidentCount"] == 3
    assert result["incidentCounts"] == {"Low": 1, "Medium": 0, "High": 0, "Critical": 2}

    # 3. Dashboard statistics show the same numbers.
    stats = data(client.get("/api/v1/dashboard/stats"))
    assert stats["totalParsedEvents"] == 74
    assert stats["suspiciousEvents"] == result["suspiciousEvents"] == 59
    assert stats["incidentsBySeverity"] == result["incidentCounts"]
    assert stats["incidentsByStatus"] == {"Open": 3, "Investigating": 0, "Resolved": 0}

    # 4. Incident list filtered to this analysis (the page does this after an upload).
    listed = client.get("/api/v1/incidents", params={"analysisId": result["analysisId"], "page": 1})
    incidents = data(listed)
    assert len(incidents) == 3
    critical_ids = sorted(item["id"] for item in incidents if item["severity"] == "Critical")
    assert critical_ids == sorted(result["criticalIncidentIds"])

    # 5. Open one incident and change its status, as incident-detail.js does.
    incident_id = critical_ids[0]
    before = data(client.get(f"/api/v1/incidents/{incident_id}", params={"evidencePage": 1}))
    assert before["status"] == "Open"
    assert len(before["evidence"]) == before["evidenceCount"]  # small burst: one page

    changed = client.patch(f"/api/v1/incidents/{incident_id}/status", json={"status": "Investigating"})
    assert data(changed)["status"] == "Investigating"

    # 6. The new status is kept and the dashboard counts follow.
    after = data(client.get(f"/api/v1/incidents/{incident_id}"))
    assert after["status"] == "Investigating"
    assert after["updatedAt"] >= before["updatedAt"]
    stats = data(client.get("/api/v1/dashboard/stats"))
    assert stats["incidentsByStatus"] == {"Open": 2, "Investigating": 1, "Resolved": 0}

    # 7. The Investigating filter now finds exactly that incident.
    investigating = data(client.get("/api/v1/incidents", params={"status": "Investigating"}))
    assert [item["id"] for item in investigating] == [incident_id]


def test_history_matches_every_upload(client: TestClient):
    names = ["auth_sample.log", "app_error_sample.log", "web_access_sample.log",
             "mixed_with_invalid_lines.log"]
    results = {name: upload(client, name) for name in names}

    history = data(client.get("/api/v1/analyses", params={"page": 1}))
    assert [item["originalFilename"] for item in history] == list(reversed(names))  # newest first

    for name, result in results.items():
        detail = data(client.get(f"/api/v1/analyses/{result['analysisId']}", params={"page": 1}))
        analysis = detail["analysis"]
        assert analysis["parsedEvents"] == result["parsedEvents"]
        assert analysis["skippedLines"] == result["skippedLines"]
        assert analysis["suspiciousEvents"] == result["suspiciousEvents"]
        assert analysis["incidentCount"] == result["incidentCount"] == len(detail["incidents"])

    # Totals on the dashboard are the sum of all uploads.
    stats = data(client.get("/api/v1/dashboard/stats"))
    assert stats["totalParsedEvents"] == sum(r["parsedEvents"] for r in results.values())
    assert stats["suspiciousEvents"] == sum(r["suspiciousEvents"] for r in results.values())
    for severity in SEVERITIES:
        assert stats["incidentsBySeverity"][severity] == sum(
            r["incidentCounts"][severity] for r in results.values())
    assert len(stats["recentAnalyses"]) == 4


def test_filters_keep_analyses_apart(client: TestClient):
    auth = upload(client, "auth_sample.log")
    web = upload(client, "web_access_sample.log")

    web_incidents = data(client.get("/api/v1/incidents", params={"analysisId": web["analysisId"]}))
    assert [item["incidentType"] for item in web_incidents] == ["REPEATED_SERVER_ERROR"]

    auth_stats = data(client.get("/api/v1/dashboard/stats", params={"analysisId": auth["analysisId"]}))
    assert auth_stats["totalParsedEvents"] == 74
    assert auth_stats["incidentsBySeverity"] == auth["incidentCounts"]


def test_rejected_upload_changes_nothing_and_leaves_no_temp_file(client: TestClient):
    upload(client, "auth_sample.log")
    stats_before = data(client.get("/api/v1/dashboard/stats"))

    for name, content in [("notes.pdf", b"%PDF-1.4"), ("empty.log", b""), ("hello.txt", b"hello\n")]:
        response = client.post("/api/v1/analyses", files={"file": (name, content, "text/plain")})
        assert response.status_code in (400, 415, 422), name
        error = response.json()
        assert error["success"] is False
        assert error["error"]["code"] and error["error"]["message"]  # the page shows this message

    assert data(client.get("/api/v1/dashboard/stats")) == stats_before
    leftover = list(client.upload_dir.rglob("*")) if client.upload_dir.exists() else []
    assert [path for path in leftover if path.is_file()] == []


def test_html_in_logs_is_stored_and_returned_as_plain_text(client: TestClient):
    """The API returns log text unchanged; the frontend sets it with textContent (see test_frontend.py)."""
    result = upload(client, "xss_test.log")
    assert result["parsedEvents"] == 6
    assert result["skippedLines"] == 0
    assert result["incidentCount"] == 1

    incident_id = data(client.get("/api/v1/incidents", params={"analysisId": result["analysisId"]}))[0]["id"]
    evidence = data(client.get(f"/api/v1/incidents/{incident_id}"))["evidence"]
    usernames = {event["username"] for event in evidence}
    assert usernames == {"<script>alert(1)</script>", "<img/src=x/onerror=alert(2)>"}


# --- Error responses the pages rely on ---

@pytest.mark.parametrize("path, code", [
    ("/api/v1/incidents/999999", "NOT_FOUND"),
    ("/api/v1/analyses/999999", "NOT_FOUND"),
    ("/api/v1/incidents?severity=Extreme", "VALIDATION_ERROR"),
    ("/api/v1/incidents?analysisId=0", "VALIDATION_ERROR"),
])
def test_errors_use_the_envelope_the_frontend_reads(client: TestClient, path: str, code: str):
    body = client.get(path).json()
    assert body["success"] is False
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]


def test_invalid_status_change_returns_field_details(client: TestClient):
    upload(client, "auth_sample.log")
    incident_id = data(client.get("/api/v1/incidents"))[0]["id"]

    response = client.patch(f"/api/v1/incidents/{incident_id}/status", json={"status": "Closed"})
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"], "the page lists details under the message"


# --- Contract: every field the pages read exists ---

def test_response_fields_match_what_the_pages_read(client: TestClient):
    result = upload(client, "web_access_sample.log")
    assert not missing(UPLOAD_FIELDS, result)
    assert set(result["incidentCounts"]) == set(SEVERITIES)

    stats = data(client.get("/api/v1/dashboard/stats"))
    assert not missing(STATS_FIELDS, stats)
    assert set(stats["incidentsBySeverity"]) == set(SEVERITIES)
    assert set(stats["incidentsByStatus"]) == set(STATUSES)
    assert not missing(RECENT_ANALYSIS_FIELDS, stats["recentAnalyses"][0])

    listed = client.get("/api/v1/incidents", params={"page": 1}).json()
    assert not missing(PAGINATION_FIELDS, listed["meta"])
    assert not missing(INCIDENT_LIST_FIELDS, listed["data"][0])

    detail = data(client.get(f"/api/v1/incidents/{listed['data'][0]['id']}", params={"evidencePage": 1}))
    assert not missing(INCIDENT_DETAIL_FIELDS, detail)
    assert not missing(PAGINATION_FIELDS, detail["evidencePagination"])
    assert not missing(EVIDENCE_FIELDS, detail["evidence"][0])

    history = client.get("/api/v1/analyses", params={"page": 1}).json()
    assert not missing(PAGINATION_FIELDS, history["meta"])
    assert not missing(ANALYSIS_LIST_FIELDS, history["data"][0])

    one = data(client.get(f"/api/v1/analyses/{result['analysisId']}", params={"page": 1}))
    assert not missing(ANALYSIS_DETAIL_FIELDS, one["analysis"])
    assert not missing(PAGINATION_FIELDS, one["incidentPagination"])


def test_evidence_pages_cover_a_large_burst(client: TestClient):
    """The Critical burst in auth_sample.log has 52 events; with 20 per page the page needs 3 pages."""
    upload(client, "auth_sample.log")
    burst = [item for item in data(client.get("/api/v1/incidents", params={"severity": "Critical"}))
             if item["incidentType"] == "FAILED_LOGIN_BURST"][0]

    seen = []
    page = 1
    while True:
        detail = data(client.get(f"/api/v1/incidents/{burst['id']}",
                                 params={"evidencePage": page, "evidenceLimit": 20}))
        seen += [event["lineNumber"] for event in detail["evidence"]]
        if page >= detail["evidencePagination"]["totalPages"]:
            break
        page += 1
    assert page == 3
    assert len(seen) == len(set(seen)) == detail["evidenceCount"] == 52
