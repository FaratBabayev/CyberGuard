"""SQL for the dashboard statistics (FR-12). Every number is a COUNT or GROUP BY, never hardcoded."""
from typing import Dict, Optional

import psycopg


def totals(connection: psycopg.Connection, analysis_id: Optional[int]) -> Dict[str, int]:
    """Total and suspicious parsed events, optionally for one analysis."""
    where, params = _analysis_filter(analysis_id)
    row = connection.execute(
        f"SELECT count(*), count(*) FILTER (WHERE is_suspicious) FROM parsed_events {where}",
        params,
    ).fetchone()
    return {"parsedEvents": int(row[0]), "suspiciousEvents": int(row[1])}


def incidents_by_severity(connection: psycopg.Connection, analysis_id: Optional[int]) -> Dict[str, int]:
    where, params = _analysis_filter(analysis_id)
    rows = connection.execute(
        f"SELECT severity, count(*) FROM incidents {where} GROUP BY severity", params
    ).fetchall()
    return {severity: int(total) for severity, total in rows}


def incidents_by_status(connection: psycopg.Connection, analysis_id: Optional[int]) -> Dict[str, int]:
    where, params = _analysis_filter(analysis_id)
    rows = connection.execute(
        f"SELECT status, count(*) FROM incidents {where} GROUP BY status", params
    ).fetchall()
    return {status: int(total) for status, total in rows}


def _analysis_filter(analysis_id: Optional[int]):
    if analysis_id is None:
        return "", []
    return "WHERE analysis_id = %s", [analysis_id]
