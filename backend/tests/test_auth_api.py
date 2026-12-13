"""Sign-in API (D-16): login, logout, current user, cookie flags, rate limit and Origin check."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.auth.limits import LoginLimiter
from backend.app.config import Settings
from backend.app.db import connect
from backend.app.main import create_app
from backend.tests.auth_helpers import TEST_PASSWORD, ensure_user, sign_in
from database.init_db import apply_schema


@pytest.fixture
def app(empty_test_schema: str, tmp_path: Path):
    apply_schema(empty_test_schema)
    settings = Settings(database_url=empty_test_schema, log_dir=tmp_path / "logs",
                        upload_dir=tmp_path / "uploads")
    application = create_app(settings)
    application.log_file = tmp_path / "logs" / "cyberguard.log"
    return application


def login(client: TestClient, username: str, password: str = TEST_PASSWORD):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def test_login_sets_an_httponly_strict_cookie_and_returns_the_role(app):
    ensure_user(app.state.settings.database_url, "alice", "analyst")
    client = TestClient(app)
    response = login(client, "alice")

    assert response.status_code == 200
    assert response.json()["data"] == {"username": "alice", "role": "analyst"}
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("cg_session=")
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/" in cookie
    assert "Max-Age=28800" in cookie
    assert "Secure" not in cookie  # COOKIE_SECURE defaults to false for http://127.0.0.1
    assert TEST_PASSWORD not in response.text
    assert client.get("/api/v1/auth/me").json()["data"] == {"username": "alice", "role": "analyst"}


def test_secure_flag_when_configured(empty_test_schema, tmp_path):
    apply_schema(empty_test_schema)
    app = create_app(Settings(database_url=empty_test_schema, log_dir=tmp_path / "logs", cookie_secure=True))
    ensure_user(empty_test_schema, "alice", "analyst")
    assert "Secure" in login(TestClient(app), "alice").headers["set-cookie"]


def test_username_is_case_insensitive(app):
    ensure_user(app.state.settings.database_url, "alice", "viewer")
    assert login(TestClient(app), "  Alice ").status_code == 200


def test_wrong_password_and_unknown_user_get_the_same_answer(app):
    ensure_user(app.state.settings.database_url, "alice", "analyst")
    wrong_password = login(TestClient(app), "alice", "not-the-password")
    unknown_user = login(TestClient(app), "nobody", "not-the-password")
    assert wrong_password.status_code == unknown_user.status_code == 401
    assert wrong_password.json() == unknown_user.json()
    assert wrong_password.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert "set-cookie" not in wrong_password.headers


def test_disabled_user_cannot_sign_in_and_loses_access(app):
    url = app.state.settings.database_url
    client = sign_in(TestClient(app), "analyst")
    ensure_user(url, "analyst", "analyst", active=False)
    assert client.get("/api/v1/auth/me").status_code == 401
    assert login(TestClient(app), "analyst").status_code == 401


@pytest.mark.parametrize("body", [{}, {"username": "alice"}, {"username": "", "password": "x"},
                                  {"username": "a" * 65, "password": "x"},
                                  {"username": "alice", "password": "x" * 257}])
def test_invalid_login_bodies_are_rejected(app, body):
    response = TestClient(app).post("/api/v1/auth/login", json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_five_failures_block_the_sixth_attempt_even_with_the_right_password(app):
    ensure_user(app.state.settings.database_url, "alice", "analyst")
    client = TestClient(app)
    for _ in range(5):
        assert login(client, "alice", "wrong-password-1").status_code == 401
    response = login(client, "alice")
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "TOO_MANY_ATTEMPTS"


def test_limiter_forgets_failures_after_fifteen_minutes():
    now = [0.0]
    limiter = LoginLimiter(clock=lambda: now[0])
    for _ in range(5):
        limiter.record_failure("alice", "10.0.0.1")
    assert limiter.blocked("alice", "10.0.0.1")
    assert not limiter.blocked("alice", "10.0.0.2")  # per username + IP
    assert not limiter.blocked("bob", "10.0.0.1")
    now[0] = 15 * 60
    assert not limiter.blocked("alice", "10.0.0.1")


def test_logout_ends_the_session_on_the_server(app):
    client = sign_in(TestClient(app), "analyst")
    token = client.cookies.get("cg_session")
    response = client.post("/api/v1/auth/logout")
    assert response.status_code == 200
    assert 'cg_session=""' in response.headers["set-cookie"] or "Max-Age=0" in response.headers["set-cookie"]

    # Even a copy of the old cookie no longer works.
    stolen = TestClient(app)
    stolen.cookies.set("cg_session", token)
    assert stolen.get("/api/v1/auth/me").status_code == 401
    with connect(app.state.settings.database_url) as connection:
        assert connection.execute("SELECT count(*) FROM sessions").fetchone()[0] == 0


def test_logout_without_a_session_is_harmless(app):
    assert TestClient(app).post("/api/v1/auth/logout").status_code == 200


def test_expired_session_gets_401(app):
    client = sign_in(TestClient(app), "viewer")
    with connect(app.state.settings.database_url) as connection:
        connection.execute("UPDATE sessions SET created_at = now() - interval '9 hours', "
                           "expires_at = now() - interval '1 hour'")
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


def test_me_without_cookie_or_with_a_forged_cookie_gets_401(app):
    assert TestClient(app).get("/api/v1/auth/me").status_code == 401
    forged = TestClient(app)
    forged.cookies.set("cg_session", "forged-token")
    assert forged.get("/api/v1/auth/me").status_code == 401


def test_post_from_another_origin_is_refused(app):
    ensure_user(app.state.settings.database_url, "alice", "analyst")
    client = TestClient(app)
    response = client.post("/api/v1/auth/login", headers={"Origin": "https://evil.example"},
                           json={"username": "alice", "password": TEST_PASSWORD})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN_ORIGIN"
    same_origin = client.post("/api/v1/auth/login", headers={"Origin": "http://testserver"},
                              json={"username": "alice", "password": TEST_PASSWORD})
    assert same_origin.status_code == 200
    # Reading is never blocked by the Origin check.
    assert client.get("/api/v1/auth/me", headers={"Origin": "https://evil.example"}).status_code == 200


def test_passwords_are_never_written_to_the_log(app):
    ensure_user(app.state.settings.database_url, "alice", "analyst")
    client = TestClient(app)
    login(client, "alice", "wrong-password-xyz")
    login(client, "alice")
    client.post("/api/v1/auth/logout")
    log_text = app.log_file.read_text(encoding="utf-8")
    assert "wrong-password-xyz" not in log_text and TEST_PASSWORD not in log_text
    assert "Sign-in failed for alice" in log_text and "Sign-in succeeded for alice" in log_text
    assert "Signed out: alice" in log_text


def test_odd_usernames_are_not_written_to_the_log(app):
    login(TestClient(app), "evil\nFAKE LOG LINE", "whatever-password")
    assert "FAKE LOG LINE" not in app.log_file.read_text(encoding="utf-8")


def test_database_down_during_sign_in_is_a_503(tmp_path):
    app = create_app(Settings(database_url="postgresql://cyberguard:unused@127.0.0.1:1/cyberguard_test",
                              log_dir=tmp_path / "logs"))
    client = TestClient(app)
    assert login(client, "alice").status_code == 503
    client.cookies.set("cg_session", "some-token")
    assert client.get("/api/v1/auth/me").status_code == 503
