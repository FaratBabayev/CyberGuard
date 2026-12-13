"""SQL for incidents and their evidence links (FR-07, FR-08)."""
import json
from typing import Iterable, List, Optional, Tuple

import psycopg
from psycopg.rows import dict_row

from backend.app.services.detection_rules import Incident


def insert_incident(connection: psycopg.Connection, analysis_id: int, incident: Incident) -> int:
    """Insert one incident with status Open and return its ID."""
    row = connection.execute(
        """
        INSERT INTO incidents (analysis_id, incident_type, severity, status, title, source_ip,
                               endpoint, component, normalized_message, event_count,
                               window_start, window_end, evidence)
        VALUES (%s, %s, %s, 'Open', %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            analysis_id, incident.incident_type, incident.severity, incident.title,
            incident.source_ip, incident.endpoint, incident.component,
            incident.normalized_message, incident.event_count,
            incident.window_start, incident.window_end,
            json.dumps(incident.summary, sort_keys=True),
        ),
    ).fetchone()
    return int(row[0])


def link_evidence(connection: psycopg.Connection, incident_id: int,
                  event_ids: Iterable[int]) -> None:
    """Record which parsed events belong to an incident."""
    rows = [(incident_id, event_id) for event_id in event_ids]
    if rows:
        with connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO incident_events (incident_id, event_id) VALUES (%s, %s)", rows
            )


# --- Queries for the API (Phase 6) ---

INCIDENT_COLUMNS = """
    i.id, i.analysis_id, i.incident_type, i.severity, i.status, i.title, i.source_ip,
    i.endpoint, i.component, i.normalized_message,
    i.event_count AS peak_count,
    (SELECT count(*) FROM incident_events ie WHERE ie.incident_id = i.id) AS evidence_count,
    i.window_start, i.window_end, i.created_at, i.updated_at, i.evidence,
    (SELECT u.username FROM users u WHERE u.id = i.status_changed_by) AS status_changed_by
"""


def _dict_cursor(connection: psycopg.Connection):
    return connection.cursor(row_factory=dict_row)


def list_incidents(connection: psycopg.Connection, *, severity: Optional[str],
                   status: Optional[str], analysis_id: Optional[int],
                   limit: int, offset: int) -> Tuple[List[dict], int]:
    """Newest first. Returns (rows for this page, total matching rows)."""
    clauses, params = [], []
    if severity is not None:
        clauses.append("i.severity = %s")
        params.append(severity)
    if status is not None:
        clauses.append("i.status = %s")
        params.append(status)
    if analysis_id is not None:
        clauses.append("i.analysis_id = %s")
        params.append(analysis_id)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    with _dict_cursor(connection) as cursor:
        cursor.execute(
            f"SELECT {INCIDENT_COLUMNS} FROM incidents i {where} "
            "ORDER BY i.created_at DESC, i.id DESC LIMIT %s OFFSET %s",
            params + [limit, offset],
        )
        rows = cursor.fetchall()
        cursor.execute(f"SELECT count(*) AS total FROM incidents i {where}", params)
        total = int(cursor.fetchone()["total"])
    return rows, total


def get_incident(connection: psycopg.Connection, incident_id: int) -> Optional[dict]:
    with _dict_cursor(connection) as cursor:
        cursor.execute(f"SELECT {INCIDENT_COLUMNS} FROM incidents i WHERE i.id = %s", (incident_id,))
        return cursor.fetchone()


def list_evidence(connection: psycopg.Connection, incident_id: int,
                  limit: int, offset: int) -> List[dict]:
    """Evidence events of one incident, in log order."""
    with _dict_cursor(connection) as cursor:
        cursor.execute(
            """
            SELECT p.id, p.line_number, p.occurred_at, p.log_level, p.event_type, p.outcome,
                   p.username, p.source_ip, p.endpoint, p.http_method, p.http_status,
                   p.component, p.message, p.is_suspicious
            FROM incident_events ie
            JOIN parsed_events p ON p.id = ie.event_id
            WHERE ie.incident_id = %s
            ORDER BY p.line_number, p.id
            LIMIT %s OFFSET %s
            """,
            (incident_id, limit, offset),
        )
        return cursor.fetchall()


def update_status(connection: psycopg.Connection, incident_id: int, status: str,
                  changed_by: Optional[int] = None) -> bool:
    """Set the status, updated_at and who changed it. Returns False if the incident does not exist."""
    row = connection.execute(
        "UPDATE incidents SET status = %s, updated_at = now(), status_changed_by = %s "
        "WHERE id = %s RETURNING id",
        (status, changed_by, incident_id),
    ).fetchone()
    return row is not None
