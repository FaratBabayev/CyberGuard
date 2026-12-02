"""SQL for the parsed_events table. Only extracted fields are stored, never raw lines (FR-16)."""
from typing import Iterable, Tuple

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

