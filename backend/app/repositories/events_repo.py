"""SQL for the parsed_events table. Only extracted fields are stored, never raw lines (FR-16)."""
from typing import Dict, Iterable, Sequence, Tuple

import psycopg

from backend.app.services.log_formats import ParsedEvent

INSERT_EVENT_SQL = """
    INSERT INTO parsed_events (
        analysis_id, line_number, occurred_at, log_level, event_type, outcome,
        username, source_ip, endpoint, http_method, http_status, component, message
    ) VALUES (
        %s, %s, %s, %s, %s, %s,
        %s, %s, %s, %s, %s, %s, %s
    )
"""


def insert_events(connection: psycopg.Connection, analysis_id: int,
                  events: Iterable[Tuple[int, ParsedEvent]]) -> int:
    """Insert all events for one analysis in a single executemany batch. Returns the count."""
    rows = [
        (
            analysis_id, line_number, event.occurred_at, event.log_level, event.event_type,
            event.outcome, event.username, event.source_ip, event.endpoint, event.http_method,
            event.http_status, event.component, event.message,
        )
        for line_number, event in events
    ]
    with connection.cursor() as cursor:
        cursor.executemany(INSERT_EVENT_SQL, rows)
    return len(rows)


def fetch_event_ids_by_line(connection: psycopg.Connection, analysis_id: int) -> Dict[int, int]:
    """Map line_number to parsed_events.id for one analysis."""
    rows = connection.execute(
        "SELECT line_number, id FROM parsed_events WHERE analysis_id = %s", (analysis_id,)
    ).fetchall()
    return {int(line_number): int(event_id) for line_number, event_id in rows}


def mark_suspicious(connection: psycopg.Connection, event_ids: Sequence[int]) -> None:
    """Set is_suspicious = true for the given events (FR-07)."""
    if event_ids:
        connection.execute(
            "UPDATE parsed_events SET is_suspicious = TRUE WHERE id = ANY(%s)", (list(event_ids),)
        )
