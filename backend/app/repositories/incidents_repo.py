"""SQL for incidents and their evidence links (FR-07, FR-08)."""
import json
from typing import Iterable

import psycopg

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

