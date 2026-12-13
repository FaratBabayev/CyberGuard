"""Password hashing (scrypt) and server-side sessions (D-16)."""
from datetime import datetime, timedelta, timezone

import pytest

from backend.app.auth import passwords, sessions
from backend.app.db import connect
from backend.app.repositories import users_repo
from database.init_db import apply_schema

PASSWORD = "correct-horse-battery"  # test value only


# --- passwords ---

def test_hash_round_trip():
    stored = passwords.hash_password(PASSWORD)
    assert passwords.verify_password(PASSWORD, stored)


def test_wrong_password_fails():
    stored = passwords.hash_password(PASSWORD)
    assert not passwords.verify_password(PASSWORD + "x", stored)
    assert not passwords.verify_password("", stored)


def test_same_password_gives_different_hashes():
    assert passwords.hash_password(PASSWORD) != passwords.hash_password(PASSWORD)


def test_hash_has_the_documented_format_and_no_plaintext():
    stored = passwords.hash_password(PASSWORD)
    prefix, n, r, p, salt, key = stored.split("$")
    assert (prefix, n, r, p) == ("scrypt", "16384", "8", "1")
    assert PASSWORD not in stored


@pytest.mark.parametrize("tampered", [
    "scrypt$16384$8$1$AAAA$AAAA", "bcrypt$x", "", "scrypt$16384$8$1$not-base64!$x", "scrypt$a$b$c$d$e",
])
def test_malformed_or_tampered_hash_never_matches(tampered: str):
    assert passwords.verify_password(PASSWORD, tampered) is False


def test_changing_one_character_of_the_hash_breaks_it():
    stored = passwords.hash_password(PASSWORD)
    last = stored[-3]
    tampered = stored[:-3] + ("A" if last != "A" else "B") + stored[-2:]
    assert not passwords.verify_password(PASSWORD, tampered)


@pytest.mark.parametrize("password, problem", [
    ("short", "at least 12"),
    ("x" * 257, "at most 256"),
    ("analyst.one!", ""),
    ("ANALYST.ONE1", "same as the username"),
])
def test_password_rules(password: str, problem: str):
    result = passwords.password_problem(password, "analyst.one1")
    assert (problem in result) if problem else result == ""


# --- sessions ---

@pytest.fixture
def db_url(empty_test_schema: str) -> str:
    apply_schema(empty_test_schema)
    return empty_test_schema


def _user(connection, username="alice", role="analyst") -> int:
    return users_repo.insert_user(connection, username, passwords.hash_password(PASSWORD), role)


def test_session_round_trip_and_logout(db_url: str):
    with connect(db_url) as connection:
        user_id = _user(connection)
        token = sessions.create_session(connection, user_id, hours=8)
        assert sessions.lookup(connection, token) == {"id": user_id, "username": "alice", "role": "analyst"}
        sessions.end_session(connection, token)
        assert sessions.lookup(connection, token) is None


def test_database_stores_only_the_token_hash(db_url: str):
    with connect(db_url) as connection:
        token = sessions.create_session(connection, _user(connection), hours=8)
        stored, = connection.execute("SELECT token_hash FROM sessions").fetchone()
    assert stored != token and token not in stored
    assert stored == sessions.token_hash(token)


def test_expired_session_is_rejected_and_cleaned_up(db_url: str):
    with connect(db_url) as connection:
        user_id = _user(connection)
        token = sessions.create_session(connection, user_id, hours=8)
        connection.execute("UPDATE sessions SET created_at = now() - interval '9 hours', "
                           "expires_at = now() - interval '1 hour'")
        assert sessions.lookup(connection, token) is None
        sessions.create_session(connection, user_id, hours=8)  # sign-in removes expired rows
        count, = connection.execute("SELECT count(*) FROM sessions").fetchone()
    assert count == 1


def test_disabled_user_has_no_session(db_url: str):
    with connect(db_url) as connection:
        token = sessions.create_session(connection, _user(connection), hours=8)
        users_repo.set_active(connection, "alice", False)
        assert sessions.lookup(connection, token) is None


@pytest.mark.parametrize("token", [None, "", "not-a-real-token", "x" * 500])
def test_unknown_or_odd_tokens_are_rejected(db_url: str, token):
    with connect(db_url) as connection:
        assert sessions.lookup(connection, token) is None
