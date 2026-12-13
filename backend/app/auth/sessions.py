"""Server-side sessions (D-16).

The browser gets a random token in an HttpOnly cookie. The database stores only the SHA-256 of
that token, so a copy of the sessions table cannot be used to sign in. Logging out or disabling a
user deletes the session rows, which ends access at once.
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import psycopg

from backend.app.repositories import users_repo

COOKIE_NAME = "cg_session"
TOKEN_BYTES = 32


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(connection: psycopg.Connection, user_id: int, hours: int) -> str:
    """Store a new session and return the token for the cookie (never stored itself)."""
    users_repo.delete_expired_sessions(connection)  # housekeeping on every sign-in
    token = secrets.token_urlsafe(TOKEN_BYTES)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=hours)
    users_repo.insert_session(connection, token_hash(token), user_id, expires_at)
    return token


def lookup(connection: psycopg.Connection, token: Optional[str]) -> Optional[dict]:
    """The signed-in user for this token ({id, username, role}), or None."""
    if not token or len(token) > 128:
        return None
    return users_repo.session_user(connection, token_hash(token))


def end_session(connection: psycopg.Connection, token: Optional[str]) -> None:
    if token and len(token) <= 128:
        users_repo.delete_session(connection, token_hash(token))
