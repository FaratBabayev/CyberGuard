"""End-to-end test of the whole system (Phase 11).

upload -> parse -> detect -> Telegram (fake) -> AI explanation and summary (fake)
-> dashboard numbers -> status change -> history, then the same with AI failing.
Gemini and Telegram are fakes, so this runs offline and can be repeated.
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.alerts.rules import AlertService
from backend.app.config import Settings
from backend.app.main import create_app
from backend.tests.ai_fakes import SAMPLES, FakeGemini
from backend.tests.auth_helpers import sign_in
from database.init_db import apply_schema


class FakeSender:
    configured = True

    def __init__(self):
        self.messages = []

    def send_alert(self, text: str) -> bool:
        self.messages.append(text)
        return True


@pytest.fixture
def system(empty_test_schema: str, tmp_path: Path):
    apply_schema(empty_test_schema)
    settings = Settings(database_url=empty_test_schema, log_dir=tmp_path / "logs",
                        upload_dir=tmp_path / "uploads")
    app = create_app(settings)
    sender, gemini = FakeSender(), FakeGemini()
    app.state.ai_client = gemini
    app.state.alerts = AlertService(sender, database_url=empty_test_schema, run_in_background=False)
    return sign_in(TestClient(app), "analyst"), sender, gemini, tmp_path


def upload(client: TestClient, name: str) -> dict:
    path = SAMPLES / name
    response = client.post("/api/v1/analyses", files={"file": (path.name, path.read_bytes(), "text/plain")})
    assert response.status_code == 201, response.text
    return response.json()["data"]


def test_full_journey_from_upload_to_dashboard(system):
    client, sender, gemini, tmp_path = system

    # 1. The dashboard page and health check are up.
    assert client.get("/").status_code == 200
    assert client.get("/health").json()["data"]["status"] == "ok"

    # 2. Upload all samples: parse + detect + save (FR-01 to FR-09b, FR-15, FR-16).
    results = {name: upload(client, name) for name in
               ("auth_sample.log", "app_error_sample.log", "web_access_sample.log",
                "mixed_with_invalid_lines.log")}
    auth = results["auth_sample.log"]
    assert (auth["parsedEvents"], auth["incidentCount"], len(auth["criticalIncidentIds"])) == (74, 3, 2)
    assert results["mixed_with_invalid_lines.log"]["skippedLines"] == 6
    assert not list((tmp_path / "uploads").rglob("*.tmp"))  # temp files deleted

    # 3. Telegram: one alert per Critical incident (FR-22), nothing for Low ones.
    assert len(sender.messages) == 2
    assert all(message.startswith("[ALERT][BUSINESS] FR-22 Critical incident #") for message in sender.messages)

    # 4. Dashboard statistics add up (FR-12).
    stats = client.get("/api/v1/dashboard/stats").json()["data"]
    assert stats["totalParsedEvents"] == 74 + 21 + 26 + 6
    assert stats["suspiciousEvents"] == 59 + 6 + 5
    assert stats["incidentsBySeverity"] == {"Low": 3, "Medium": 0, "High": 0, "Critical": 2}

    # 5. AI explanation of a Critical incident and AI summary of the analysis (FR-18, FR-19).
    critical_id = auth["criticalIncidentIds"][0]
    explanation = client.post(f"/api/v1/incidents/{critical_id}/explanation").json()["data"]["explanation"]
    assert "Investigation steps:" in explanation["text"]
    summary = client.post(f"/api/v1/analyses/{auth['analysisId']}/summary")
    assert summary.status_code == 200
    assert all("<script>" not in prompt for prompt in gemini.prompts)

    # 6. Status change shows on the dashboard (FR-11).
    client.patch(f"/api/v1/incidents/{critical_id}/status", json={"status": "Resolved"})
    by_status = client.get("/api/v1/dashboard/stats").json()["data"]["incidentsByStatus"]
    assert by_status == {"Open": 4, "Investigating": 0, "Resolved": 1}

    # 7. History lists every upload, newest first (FR-17).
    history = client.get("/api/v1/analyses").json()["data"]
    assert [item["originalFilename"] for item in history][0] == "mixed_with_invalid_lines.log"
    assert len(history) == 4


def test_everything_keeps_working_when_ai_is_down(system):
    client, sender, gemini, _ = system
    gemini.fail_reason = "timeout: no answer within 20 seconds"
    auth = upload(client, "auth_sample.log")
    incident_id = auth["criticalIncidentIds"][0]

    for _ in range(3):
        response = client.post(f"/api/v1/incidents/{incident_id}/explanation")
        assert response.status_code == 200  # FR-21: a labelled rule-based fallback
        assert response.json()["data"]["explanation"]["label"] == "Fallback (AI unavailable)"

    # Detection, details, dashboard and history are unaffected.
    assert client.get(f"/api/v1/incidents/{incident_id}").status_code == 200
    assert client.get("/api/v1/dashboard/stats").json()["data"]["incidentsBySeverity"]["Critical"] == 2
    assert client.get(f"/api/v1/analyses/{auth['analysisId']}").status_code == 200

    # 2 Critical alerts + 1 warning for 3 AI failures in a row (FR-27).
    assert [message.split()[0] for message in sender.messages] == ["[ALERT][BUSINESS]", "[ALERT][BUSINESS]", "[ALERT][AI]"]
