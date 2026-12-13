"""Test helpers for sign-in (D-16).

sign_in()       creates the user in the test database (if needed) and signs in through the real
                POST /api/v1/auth/login, so the client carries a real session cookie.
offline_user()  for tests whose app has no database: replaces the session lookup with a fixed
                user, so checks that happen before any database access (file type, size, ...) can
                still be tested. Authentication itself is tested with real sessions only.
"""
from typing import Optional

from fastapi.testclient import TestClient

from backend.app.auth.dependencies import current_user
from backend.app.auth.passwords import hash_password
from backend.app.db import connect

TEST_PASSWORD = "test-only-password-123"  # used only against the _test database
_cached_hash: Optional[str] = None


def _password_hash() -> str:
    global _cached_hash
    if _cached_hash is None:  # scrypt is slow on purpose; hash once per test run
        _cached_hash = hash_password(TEST_PASSWORD)
    return _cached_hash


def ensure_user(database_url: str, username: str, role: str, active: bool = True) -> int:
    with connect(database_url) as connection:
        row = connection.execute(
            """
            INSERT INTO users (username, password_hash, role, is_active) VALUES (%s, %s, %s, %s)
            ON CONFLICT (username) DO UPDATE SET role = EXCLUDED.role, is_active = EXCLUDED.is_active
            RETURNING id
            """,
            (username, _password_hash(), role, active),
        ).fetchone()
    return int(row[0])


def sign_in(client: TestClient, role: str = "analyst", username: Optional[str] = None) -> TestClient:
    """Sign the client in as a user with this role. Returns the same client."""
    username = username or role
    ensure_user(client.app.state.settings.database_url, username, role)
    response = client.post("/api/v1/auth/login", json={"username": username, "password": TEST_PASSWORD})
    assert response.status_code == 200, response.text
    return client


def signed_in_client(app, role: str = "analyst", **client_options) -> TestClient:
    return sign_in(TestClient(app, **client_options), role)


def offline_user(app, role: str = "analyst"):
    """Use a fixed user without a database (see the module docstring). Returns the app."""
    app.dependency_overrides[current_user] = lambda: {"id": None, "username": f"offline-{role}", "role": role}
    return app
