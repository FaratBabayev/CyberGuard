"""Every API route x {anonymous, viewer, analyst} (D-16). The server is the real check.

A guard test also fails when a new /api route is added without being listed here, so no route can
silently be left open.
"""
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.db import connect
from backend.app.main import create_app
from backend.tests.ai_fakes import SAMPLES, FakeGemini
from backend.tests.auth_helpers import sign_in
from database.init_db import apply_schema

# (method, path template) -> expected status for (anonymous, viewer, analyst)
MATRIX = {
    ("GET", "/api/v1/dashboard/stats"): (401, 200, 200),
    ("GET", "/api/v1/monitoring/metrics"): (401, 200, 200),
    ("GET", "/api/v1/analyses"): (401, 200, 200),
    ("GET", "/api/v1/analyses/{analysis_id}"): (401, 200, 200),
    ("GET", "/api/v1/analyses/{analysis_id}/summary"): (401, 200, 200),
    ("POST", "/api/v1/analyses/{analysis_id}/summary"): (401, 403, 200),
    ("POST", "/api/v1/analyses"): (401, 403, 201),
    ("GET", "/api/v1/incidents"): (401, 200, 200),
    ("GET", "/api/v1/incidents/{incident_id}"): (401, 200, 200),
    ("PATCH", "/api/v1/incidents/{incident_id}/status"): (401, 403, 200),
    ("GET", "/api/v1/incidents/{incident_id}/explanation"): (401, 200, 200),
    ("POST", "/api/v1/incidents/{incident_id}/explanation"): (401, 403, 200),
    ("GET", "/api/v1/auth/me"): (401, 200, 200),
}
# Routes that must work without signing in.
PUBLIC = {("POST", "/api/v1/auth/login"), ("POST", "/api/v1/auth/logout"), ("GET", "/health")}
ROLES = ("anonymous", "viewer", "analyst")


@pytest.fixture
def setup(empty_test_schema: str, tmp_path: Path):
    apply_schema(empty_test_schema)
    app = create_app(Settings(database_url=empty_test_schema, log_dir=tmp_path / "logs",
                              upload_dir=tmp_path / "uploads"))
    app.state.ai_client = FakeGemini()
    analyst = sign_in(TestClient(app), "analyst")
    path = SAMPLES / "auth_sample.log"
    analysis = analyst.post("/api/v1/analyses", files={"file": (path.name, path.read_bytes(), "text/plain")})
    analysis_id = analysis.json()["data"]["analysisId"]
    incident_id = analysis.json()["data"]["criticalIncidentIds"][0]
    clients = {"anonymous": TestClient(app), "viewer": sign_in(TestClient(app), "viewer"), "analyst": analyst}
    return app, clients, {"analysis_id": analysis_id, "incident_id": incident_id}


def call(client: TestClient, method: str, template: str, ids: dict):
    path = template.format(**ids)
    if method == "POST" and template == "/api/v1/analyses":
        sample = SAMPLES / "web_access_sample.log"
        return client.post(path, files={"file": (sample.name, sample.read_bytes(), "text/plain")})
    if method == "PATCH":
        return client.patch(path, json={"status": "Investigating"})
    return client.request(method, path)


@pytest.mark.parametrize("route", sorted(MATRIX), ids=lambda r: f"{r[0]} {r[1]}")
def test_every_route_checks_sign_in_and_role(setup, route):
    app, clients, ids = setup
    method, template = route
    for role, expected in zip(ROLES, MATRIX[route]):
        response = call(clients[role], method, template, ids)
        assert response.status_code == expected, f"{role}: {method} {template} -> {response.text}"
        if expected == 401:
            assert response.json()["error"]["code"] == "UNAUTHENTICATED"
        if expected == 403:
            assert response.json()["error"]["code"] == "FORBIDDEN"


def test_every_api_route_is_in_the_matrix(setup):
    app, _, _ = setup
    routes = {(method, route.path) for route in app.routes if isinstance(route, APIRoute)
              for method in route.methods if route.path.startswith(("/api", "/health"))}
    unlisted = routes - set(MATRIX) - PUBLIC
    assert not unlisted, f"add these routes to MATRIX or PUBLIC: {sorted(unlisted)}"


@pytest.mark.parametrize("path", ["/health", "/", "/index.html", "/docs", "/openapi.json"])
def test_public_pages_need_no_sign_in(setup, path):
    _, clients, _ = setup
    assert clients["anonymous"].get(path).status_code == 200


def test_viewer_upload_is_refused_and_nothing_is_stored(setup):
    app, clients, _ = setup
    with connect(app.state.settings.database_url) as connection:
        before, = connection.execute("SELECT count(*) FROM analyses").fetchone()
    sample = SAMPLES / "web_access_sample.log"
    response = clients["viewer"].post("/api/v1/analyses",
                                      files={"file": (sample.name, sample.read_bytes(), "text/plain")})
    assert response.status_code == 403
    with connect(app.state.settings.database_url) as connection:
        after, = connection.execute("SELECT count(*) FROM analyses").fetchone()
    assert after == before


def test_viewer_cannot_change_status_or_spend_ai_quota(setup):
    app, clients, ids = setup
    gemini = app.state.ai_client
    calls_before = len(gemini.prompts)
    clients["viewer"].patch(f"/api/v1/incidents/{ids['incident_id']}/status", json={"status": "Resolved"})
    clients["viewer"].post(f"/api/v1/incidents/{ids['incident_id']}/explanation")
    clients["viewer"].post(f"/api/v1/analyses/{ids['analysis_id']}/summary")
    assert len(gemini.prompts) == calls_before
    incident = clients["viewer"].get(f"/api/v1/incidents/{ids['incident_id']}").json()["data"]
    assert incident["status"] == "Open"


def test_uploaded_by_and_status_changed_by_are_recorded(setup):
    _, clients, ids = setup
    analysis = clients["viewer"].get(f"/api/v1/analyses/{ids['analysis_id']}").json()["data"]["analysis"]
    assert analysis["uploadedBy"] == "analyst"

    before = clients["viewer"].get(f"/api/v1/incidents/{ids['incident_id']}").json()["data"]
    assert before["statusChangedBy"] is None
    clients["analyst"].patch(f"/api/v1/incidents/{ids['incident_id']}/status", json={"status": "Resolved"})
    after = clients["viewer"].get(f"/api/v1/incidents/{ids['incident_id']}").json()["data"]
    assert after["statusChangedBy"] == "analyst"


def test_signed_in_request_with_database_down_is_503_not_401(tmp_path):
    app = create_app(Settings(database_url="postgresql://cyberguard:unused@127.0.0.1:1/cyberguard_test",
                              log_dir=tmp_path / "logs"))
    client = TestClient(app)
    client.cookies.set("cg_session", "token-from-an-earlier-sign-in")
    response = client.get("/api/v1/dashboard/stats")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
