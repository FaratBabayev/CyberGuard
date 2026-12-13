"""SQL for the business and AI metrics (M4-M6). They come from stored rows, so they survive a restart."""
from typing import List

import psycopg

AI_RECENT_HOURS = 24  # older AI requests do not count: yesterday's outage must not alert today


def critical_incidents_last_hour(connection: psycopg.Connection) -> int:
    """M4: Critical incidents created in the last 60 minutes."""
    return connection.execute(
        "SELECT count(*) FROM incidents WHERE severity = 'Critical' "
        "AND created_at > now() - interval '60 minutes'"
    ).fetchone()[0]


def recent_ai_latencies(connection: psycopg.Connection, limit: int = 20) -> List[int]:
    """M5: latency of the newest AI requests that really called Gemini (attempts > 0)."""
    rows = connection.execute(
        "SELECT latency_ms FROM ai_outputs "
        "WHERE attempts > 0 AND latency_ms IS NOT NULL "
        f"AND created_at > now() - interval '{AI_RECENT_HOURS} hours' "
        "ORDER BY created_at DESC, id DESC LIMIT %s",
        (limit,),
    ).fetchall()
    return [row[0] for row in rows]


def recent_ai_statuses(connection: psycopg.Connection, limit: int = 10) -> List[str]:
    """M6: status (success, fallback, unavailable) of the newest AI requests."""
    rows = connection.execute(
        "SELECT status FROM ai_outputs "
        f"WHERE created_at > now() - interval '{AI_RECENT_HOURS} hours' "
        "ORDER BY created_at DESC, id DESC LIMIT %s",
        (limit,),
    ).fetchall()
    return [row[0] for row in rows]
