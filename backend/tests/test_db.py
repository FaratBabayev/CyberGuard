"""Tests for the schema (database/schema.sql). They use TEST_DATABASE_URL only."""
import psycopg
import pytest

from backend.app.db import connect
from database.init_db import apply_schema

TABLE_NAMES = ("analyses", "parsed_events", "incidents", "incident_events", "ai_outputs", "sent_alerts",
               "users", "sessions")


def _existing_tables(database_url: str) -> set:
    with connect(database_url) as connection:
        rows = connection.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = ANY(%s)",
            (list(TABLE_NAMES),),
        ).fetchall()
    return {row[0] for row in rows}


def test_schema_creates_all_tables_in_test_database(empty_test_schema: str):
    assert _existing_tables(empty_test_schema) == set()

    apply_schema(empty_test_schema)

    assert _existing_tables(empty_test_schema) == set(TABLE_NAMES)


def test_schema_can_be_applied_twice(empty_test_schema: str):
    apply_schema(empty_test_schema)
    apply_schema(empty_test_schema)

    assert _existing_tables(empty_test_schema) == set(TABLE_NAMES)


def test_severity_check_rejects_unknown_value(empty_test_schema: str):
    apply_schema(empty_test_schema)
    with connect(empty_test_schema) as connection:
        analysis_id = connection.execute(
            "INSERT INTO analyses (original_filename, file_size_bytes) "
            "VALUES ('sample.log', 10) RETURNING id"
        ).fetchone()[0]

    with pytest.raises(psycopg.errors.CheckViolation):
        with connect(empty_test_schema) as connection:
            connection.execute(
                "INSERT INTO incidents (analysis_id, incident_type, severity, title, "
                "event_count, evidence) VALUES (%s, 'FAILED_LOGIN_BURST', 'Severe', "
                "'test', 1, 'test')",
                (analysis_id,),
            )


# --- users and sessions (sign-in, D-16) ---

VALID_HASH = "scrypt$16384$8$1$c2FsdA==$aGFzaA=="
TOKEN_HASH = "a" * 64


def _insert_user(connection, username="analyst1", role="analyst", password_hash=VALID_HASH) -> int:
    return connection.execute(
        "INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s) RETURNING id",
        (username, password_hash, role),
    ).fetchone()[0]


def test_duplicate_username_is_rejected(empty_test_schema: str):
    apply_schema(empty_test_schema)
    with connect(empty_test_schema) as connection:
        _insert_user(connection)
    with pytest.raises(psycopg.errors.UniqueViolation):
        with connect(empty_test_schema) as connection:
            _insert_user(connection)


@pytest.mark.parametrize("username", ["ab", "Alice", "has space", "x" * 33, "semi;colon"])
def test_invalid_username_is_rejected(empty_test_schema: str, username: str):
    apply_schema(empty_test_schema)
    with pytest.raises(psycopg.errors.CheckViolation):
        with connect(empty_test_schema) as connection:
            _insert_user(connection, username=username)


def test_unknown_role_is_rejected(empty_test_schema: str):
    apply_schema(empty_test_schema)
    with pytest.raises(psycopg.errors.CheckViolation):
        with connect(empty_test_schema) as connection:
            _insert_user(connection, role="admin")


def test_plain_text_password_cannot_be_stored(empty_test_schema: str):
    apply_schema(empty_test_schema)
    with pytest.raises(psycopg.errors.CheckViolation):
        with connect(empty_test_schema) as connection:
            _insert_user(connection, password_hash="correct horse battery staple")


def test_deleting_a_user_deletes_their_sessions(empty_test_schema: str):
    apply_schema(empty_test_schema)
    with connect(empty_test_schema) as connection:
        user_id = _insert_user(connection)
        connection.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s, %s, now() + interval '1 hour')",
            (TOKEN_HASH, user_id),
        )
        connection.execute("DELETE FROM users WHERE id = %s", (user_id,))
        remaining, = connection.execute("SELECT count(*) FROM sessions").fetchone()
    assert remaining == 0


def test_session_must_expire_after_it_was_created(empty_test_schema: str):
    apply_schema(empty_test_schema)
    with connect(empty_test_schema) as connection:
        user_id = _insert_user(connection)
    with pytest.raises(psycopg.errors.CheckViolation):
        with connect(empty_test_schema) as connection:
            connection.execute(
                "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s, %s, now() - interval '1 second')",
                (TOKEN_HASH, user_id),
            )


def test_session_for_a_missing_user_is_rejected(empty_test_schema: str):
    apply_schema(empty_test_schema)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with connect(empty_test_schema) as connection:
            connection.execute(
                "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s, 999, now() + interval '1 hour')",
                (TOKEN_HASH,),
            )
