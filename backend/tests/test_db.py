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


# --- keys, cascades and checks on the analysis tables (rubric: DB keys and constraints) ---

def _analysis(connection) -> int:
    return connection.execute(
        "INSERT INTO analyses (original_filename, file_size_bytes) VALUES ('a.log', 10) RETURNING id"
    ).fetchone()[0]


def _event(connection, analysis_id: int, line: int = 1) -> int:
    return connection.execute(
        "INSERT INTO parsed_events (analysis_id, line_number, event_type) VALUES (%s, %s, 'login_failure') "
        "RETURNING id", (analysis_id, line)).fetchone()[0]


def _incident(connection, analysis_id: int, severity: str = "Critical") -> int:
    return connection.execute(
        "INSERT INTO incidents (analysis_id, incident_type, severity, title, event_count, evidence) "
        "VALUES (%s, 'FAILED_LOGIN_BURST', %s, 't', 5, '{}') RETURNING id", (analysis_id, severity)).fetchone()[0]


def test_incident_for_a_missing_analysis_is_rejected(empty_test_schema: str):
    apply_schema(empty_test_schema)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with connect(empty_test_schema) as connection:
            _incident(connection, 9999)


def test_deleting_an_analysis_removes_its_events_incidents_links_and_ai_outputs(empty_test_schema: str):
    apply_schema(empty_test_schema)
    with connect(empty_test_schema) as connection:
        analysis_id = _analysis(connection)
        event_id = _event(connection, analysis_id)
        incident_id = _incident(connection, analysis_id)
        connection.execute("INSERT INTO incident_events VALUES (%s, %s)", (incident_id, event_id))
        connection.execute("INSERT INTO ai_outputs (incident_id, output_type, status) "
                           "VALUES (%s, 'incident_explanation', 'unavailable')", (incident_id,))
        connection.execute("DELETE FROM analyses WHERE id = %s", (analysis_id,))
        counts = [connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                  for table in ("parsed_events", "incidents", "incident_events", "ai_outputs")]
    assert counts == [0, 0, 0, 0]


def test_the_same_evidence_link_cannot_be_stored_twice(empty_test_schema: str):
    apply_schema(empty_test_schema)
    with connect(empty_test_schema) as connection:
        analysis_id = _analysis(connection)
        event_id, incident_id = _event(connection, analysis_id), _incident(connection, analysis_id)
        connection.execute("INSERT INTO incident_events VALUES (%s, %s)", (incident_id, event_id))
    with pytest.raises(psycopg.errors.UniqueViolation):
        with connect(empty_test_schema) as connection:
            connection.execute("INSERT INTO incident_events VALUES (%s, %s)", (incident_id, event_id))


def test_one_critical_alert_per_incident_but_many_operational_alerts(empty_test_schema: str):
    apply_schema(empty_test_schema)
    with connect(empty_test_schema) as connection:
        incident_id = _incident(connection, _analysis(connection))
        connection.execute("INSERT INTO sent_alerts (alert_type, alert_key, incident_id) "
                           "VALUES ('CRITICAL_INCIDENT', 'k', %s)", (incident_id,))
        for _ in range(3):  # operational alerts have no incident and are not limited
            connection.execute("INSERT INTO sent_alerts (alert_type, alert_key) VALUES ('HTTP_500_BURST', 'x')")
    with pytest.raises(psycopg.errors.UniqueViolation):
        with connect(empty_test_schema) as connection:
            connection.execute("INSERT INTO sent_alerts (alert_type, alert_key, incident_id) "
                               "VALUES ('CRITICAL_INCIDENT', 'k', %s)", (incident_id,))


@pytest.mark.parametrize("sql", [
    # a successful AI output needs content
    "INSERT INTO ai_outputs (analysis_id, output_type, status) VALUES ({a}, 'analysis_summary', 'success')",
    # an explanation needs an incident
    "INSERT INTO ai_outputs (analysis_id, output_type, status) VALUES ({a}, 'incident_explanation', 'unavailable')",
    # unknown incident status, negative counts, impossible HTTP status, line number 0
    "INSERT INTO incidents (analysis_id, incident_type, severity, status, title, event_count, evidence) "
    "VALUES ({a}, 'FAILED_LOGIN_BURST', 'Low', 'Closed', 't', 5, '{{}}')",
    "INSERT INTO incidents (analysis_id, incident_type, severity, title, event_count, evidence) "
    "VALUES ({a}, 'FAILED_LOGIN_BURST', 'Low', 't', 0, '{{}}')",
    "INSERT INTO analyses (original_filename, file_size_bytes) VALUES ('x', -1)",
    "INSERT INTO parsed_events (analysis_id, line_number, event_type, http_status) VALUES ({a}, 1, 'x', 700)",
    "INSERT INTO parsed_events (analysis_id, line_number, event_type) VALUES ({a}, 0, 'x')",
    "INSERT INTO incidents (analysis_id, incident_type, severity, title, event_count, evidence) "
    "VALUES ({a}, 'PORT_SCAN', 'Low', 't', 5, '{{}}')",
    "INSERT INTO sent_alerts (alert_type, alert_key) VALUES ('SOMETHING_ELSE', 'x')",
])
def test_check_constraints_reject_impossible_rows(empty_test_schema: str, sql: str):
    apply_schema(empty_test_schema)
    with connect(empty_test_schema) as connection:
        analysis_id = _analysis(connection)
    with pytest.raises(psycopg.errors.CheckViolation):
        with connect(empty_test_schema) as connection:
            connection.execute(sql.format(a=analysis_id))


def test_deleting_a_user_keeps_their_analyses(empty_test_schema: str):
    apply_schema(empty_test_schema)
    with connect(empty_test_schema) as connection:
        user_id = _insert_user(connection)
        analysis_id = connection.execute(
            "INSERT INTO analyses (original_filename, file_size_bytes, created_by) VALUES ('a', 1, %s) "
            "RETURNING id", (user_id,)).fetchone()[0]
        connection.execute("DELETE FROM users WHERE id = %s", (user_id,))
        created_by, = connection.execute("SELECT created_by FROM analyses WHERE id = %s",
                                         (analysis_id,)).fetchone()
    assert created_by is None


# --- AI output measurements (AI-1) ---

@pytest.mark.parametrize("columns, values", [
    ("latency_ms", "-1"),
    ("attempts", "3"),
])
def test_ai_measurements_must_be_plausible(empty_test_schema: str, columns: str, values: str):
    apply_schema(empty_test_schema)
    with connect(empty_test_schema) as connection:
        analysis_id = _analysis(connection)
    with pytest.raises(psycopg.errors.CheckViolation):
        with connect(empty_test_schema) as connection:
            connection.execute(
                f"INSERT INTO ai_outputs (analysis_id, output_type, status, content, {columns}) "
                f"VALUES (%s, 'analysis_summary', 'success', 'x', {values})", (analysis_id,))


def test_fallback_output_needs_content(empty_test_schema: str):
    apply_schema(empty_test_schema)
    with connect(empty_test_schema) as connection:
        analysis_id = _analysis(connection)
        connection.execute("INSERT INTO ai_outputs (analysis_id, output_type, status, content, failure_reason) "
                           "VALUES (%s, 'analysis_summary', 'fallback', 'rule-based text', 'timeout')",
                           (analysis_id,))
    with pytest.raises(psycopg.errors.CheckViolation):
        with connect(empty_test_schema) as connection:
            connection.execute("INSERT INTO ai_outputs (analysis_id, output_type, status) "
                               "VALUES (%s, 'analysis_summary', 'fallback')", (analysis_id,))
