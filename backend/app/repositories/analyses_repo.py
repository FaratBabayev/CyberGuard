"""SQL for the analyses table."""
from typing import Dict, List, Optional, Sequence, Tuple

import psycopg
from psycopg.rows import dict_row


def insert_analysis(connection: psycopg.Connection, *, original_filename: str,
                    file_size_bytes: int, total_lines: int, skipped_lines: int,
                    event_count: int, created_by: Optional[int] = None) -> int:
    """Insert one completed analysis and return its ID."""
    row = connection.execute(
        """
        INSERT INTO analyses (original_filename, file_size_bytes, status,
                              total_lines, skipped_lines, event_count, completed_at, created_by)
        VALUES (%s, %s, 'completed', %s, %s, %s, now(), %s)
        RETURNING id
        """,
        (original_filename, file_size_bytes, total_lines, skipped_lines, event_count, created_by),
    ).fetchone()
    return int(row[0])


# --- Queries for the API (Phase 6) ---

ANALYSIS_COLUMNS = """
    id, original_filename, file_size_bytes, status, total_lines, skipped_lines,
    event_count, error_message, created_at, completed_at,
    (SELECT u.username FROM users u WHERE u.id = analyses.created_by) AS uploaded_by
"""


def list_analyses(connection: psycopg.Connection, limit: int, offset: int) -> Tuple[List[dict], int]:
    """Newest first. Returns (rows for this page, total analyses)."""
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"SELECT {ANALYSIS_COLUMNS} FROM analyses ORDER BY created_at DESC, id DESC "
            "LIMIT %s OFFSET %s",
            (limit, offset),
        )
        rows = cursor.fetchall()
        cursor.execute("SELECT count(*) AS total FROM analyses")
        total = int(cursor.fetchone()["total"])
    return rows, total


def get_analysis(connection: psycopg.Connection, analysis_id: int) -> Optional[dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(f"SELECT {ANALYSIS_COLUMNS} FROM analyses WHERE id = %s", (analysis_id,))
        return cursor.fetchone()


def incident_counts_by_severity(connection: psycopg.Connection,
                                analysis_ids: Sequence[int]) -> Dict[int, Dict[str, int]]:
    """{analysis_id: {severity: count}} for the given analyses, from one GROUP BY query."""
    if not analysis_ids:
        return {}
    rows = connection.execute(
        "SELECT analysis_id, severity, count(*) FROM incidents "
        "WHERE analysis_id = ANY(%s) GROUP BY analysis_id, severity",
        (list(analysis_ids),),
    ).fetchall()
    result: Dict[int, Dict[str, int]] = {}
    for analysis_id, severity, total in rows:
        result.setdefault(int(analysis_id), {})[severity] = int(total)
    return result


def suspicious_counts(connection: psycopg.Connection, analysis_ids: Sequence[int]) -> Dict[int, int]:
    """{analysis_id: suspicious event count} for the given analyses, from one GROUP BY query."""
    if not analysis_ids:
        return {}
    rows = connection.execute(
        "SELECT analysis_id, count(*) FROM parsed_events "
        "WHERE analysis_id = ANY(%s) AND is_suspicious GROUP BY analysis_id",
        (list(analysis_ids),),
    ).fetchall()
    return {int(analysis_id): int(total) for analysis_id, total in rows}
