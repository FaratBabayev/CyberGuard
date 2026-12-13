"""SQL for sent alerts (FR-28b): one Critical incident alert per incident ID, kept in the database
so it also holds after a restart. Operational alerts are recorded here as history only."""
from typing import Optional

import psycopg


def claim_critical_alert(connection: psycopg.Connection, incident_id: int) -> bool:
    """Reserve the alert for this incident. False if it was already sent (unique index)."""
    row = connection.execute(
        """
        INSERT INTO sent_alerts (alert_type, alert_key, incident_id)
        VALUES ('CRITICAL_INCIDENT', %s, %s)
        ON CONFLICT DO NOTHING
        RETURNING id
        """,
        (f"incident:{incident_id}", incident_id),
    ).fetchone()
    return row is not None


def release_critical_alert(connection: psycopg.Connection, incident_id: int) -> None:
    """Undo a claim when Telegram did not accept the message."""
    connection.execute(
        "DELETE FROM sent_alerts WHERE alert_type = 'CRITICAL_INCIDENT' AND incident_id = %s",
        (incident_id,),
    )


def record_alert(connection: psycopg.Connection, alert_type: str, alert_key: str,
                 incident_id: Optional[int] = None, *, metric: Optional[str] = None,
                 value: Optional[float] = None, threshold: Optional[float] = None,
                 message: Optional[str] = None) -> None:
    connection.execute(
        "INSERT INTO sent_alerts (alert_type, alert_key, incident_id, metric, value, threshold, message) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (alert_type, alert_key, incident_id, metric, value, threshold, message),
    )


def recent_alerts(connection: psycopg.Connection, limit: int = 10) -> list:
    """The newest sent alerts (metric alerts and event alerts) for the monitoring page."""
    return connection.execute(
        "SELECT alert_type, metric, value, threshold, message, sent_at FROM sent_alerts "
        "ORDER BY sent_at DESC, id DESC LIMIT %s",
        (limit,),
    ).fetchall()
