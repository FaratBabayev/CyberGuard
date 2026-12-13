"""GET /api/v1/monitoring/metrics (MON-5): shape, sign-in, and that a breach shows up."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from backend.tests.auth_helpers import offline_user

UNUSED_DATABASE_URL = "postgresql://cyberguard:unused@127.0.0.1:1/cyberguard_test"


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    settings = Settings(database_url=UNUSED_DATABASE_URL, test_database_url=UNUSED_DATABASE_URL,
                        log_dir=tmp_path / "logs", upload_dir=tmp_path / "uploads")
    app = create_app(settings)
    offline_user(app, "viewer")
    return TestClient(app)


def test_anonymous_request_is_refused(tmp_path: Path):
    settings = Settings(database_url=UNUSED_DATABASE_URL, test_database_url=UNUSED_DATABASE_URL,
                        log_dir=tmp_path / "logs", upload_dir=tmp_path / "uploads")
    response = TestClient(create_app(settings)).get("/api/v1/monitoring/metrics")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


def test_viewer_can_read_all_six_metrics_with_reasons_and_runbook_links(client: TestClient):
    data = client.get("/api/v1/monitoring/metrics").json()["data"]
    assert [m["id"] for m in data["metrics"]] == ["M1", "M2", "M3", "M4", "M5", "M6"]
    for metric in data["metrics"]:
        assert metric["reason"] and metric["runbook"].startswith("RUNBOOK.md#rb-0")
        assert metric["threshold"] is not None and metric["comparator"] in (">", ">=")
    statuses = {m["id"]: m["status"] for m in data["metrics"]}
    assert statuses["M3"] == "external"
    assert statuses["M4"] == statuses["M5"] == statuses["M6"] == "insufficient_data"  # database down
    assert data["recentAlerts"] == []  # no database, so no history; the endpoint still answers


def test_error_rate_breach_is_reported_with_its_value(client: TestClient):
    for _ in range(20):
        client.get("/api/v1/incidents/42")  # database down: 503 each time
    data = client.get("/api/v1/monitoring/metrics").json()["data"]
    m2 = next(m for m in data["metrics"] if m["id"] == "M2")
    assert m2["status"] == "breach" and m2["value"] > 5
