"""SQL for the AI features: building payloads and storing AI outputs (FR-15, FR-20)."""
from typing import Dict, List, Optional

import psycopg
from psycopg.rows import dict_row


def analysis_usernames(connection: psycopg.Connection, analysis_id: int) -> List[str]:
    """Every distinct username in one analysis. Used to make sure none reaches the AI."""
    rows = connection.execute(
        "SELECT DISTINCT username FROM parsed_events WHERE analysis_id = %s AND username IS NOT NULL",
        (analysis_id,),
    ).fetchall()
    return [row[0] for row in rows]


def evidence_counts(connection: psycopg.Connection, incident_id: int) -> Dict[str, Dict[str, int]]:
    """Counts of outcomes, HTTP status codes and HTTP methods over an incident's evidence."""
    result = {}
    for key, column in (("outcomes", "p.outcome"), ("httpStatuses", "p.http_status"),
                        ("httpMethods", "p.http_method")):
        rows = connection.execute(
            f"""
            SELECT {column}, count(*) FROM incident_events ie
            JOIN parsed_events p ON p.id = ie.event_id
            WHERE ie.incident_id = %s AND {column} IS NOT NULL
            GROUP BY {column} ORDER BY {column}
            """,
            (incident_id,),
        ).fetchall()
        result[key] = {str(value): int(count) for value, count in rows}
    return result


OUTPUT_COLUMNS = ("id, output_type, status, content, model_name, created_at, latency_ms, attempts, "
                  "failure_reason")


def insert_output(connection: psycopg.Connection, *, output_type: str, status: str,
                  analysis_id: Optional[int] = None, incident_id: Optional[int] = None,
                  content: Optional[str] = None, model_name: Optional[str] = None,
                  latency_ms: Optional[int] = None, attempts: Optional[int] = None,
                  failure_reason: Optional[str] = None) -> dict:
    """Store one AI result with its duration, number of Gemini calls and (on failure) the reason."""
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"""
            INSERT INTO ai_outputs (analysis_id, incident_id, output_type, status, content, model_name,
                                    latency_ms, attempts, failure_reason)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {OUTPUT_COLUMNS}
            """,
            (analysis_id, incident_id, output_type, status, content, model_name,
             latency_ms, attempts, failure_reason),
        )
        return cursor.fetchone()


def latest_shown(connection: psycopg.Connection, *, output_type: str,
                 analysis_id: Optional[int] = None, incident_id: Optional[int] = None) -> Optional[dict]:
    """The newest text shown to users (Gemini success or rule-based fallback), or None.
    Fallbacks are included so a page reload still shows what the user saw."""
    column, value = ("incident_id", incident_id) if incident_id is not None else ("analysis_id", analysis_id)
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"""
            SELECT {OUTPUT_COLUMNS} FROM ai_outputs
            WHERE output_type = %s AND {column} = %s AND status IN ('success', 'fallback')
            ORDER BY created_at DESC, id DESC LIMIT 1
            """,
            (output_type, value),
        )
        return cursor.fetchone()
