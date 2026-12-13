"""Metric values and recent alerts for the dashboard's System health panel (MON-5).

Any signed-in user may read these numbers (viewers too). They contain no log content:
only metric values, thresholds, reasons and runbook links."""
from fastapi import APIRouter, Depends, Request

from backend.app.auth.dependencies import current_user
from backend.app.db import connect
from backend.app.repositories import alerts_repo
from backend.app.responses import success_response

router = APIRouter(prefix="/api/v1/monitoring", tags=["monitoring"])


@router.get("/metrics")
def metrics(request: Request, user: dict = Depends(current_user)):
    monitor = request.app.state.monitor
    items = monitor.snapshot()
    alerts = []
    try:
        with connect(request.app.state.settings.database_url) as connection:
            alerts = [
                {"type": row[0], "metric": row[1], "value": row[2], "threshold": row[3],
                 "message": row[4], "sentAt": row[5].isoformat()}
                for row in alerts_repo.recent_alerts(connection, 10)
            ]
    except Exception:  # the database may be down; the request metrics still answer
        alerts = []
    return success_response({"metrics": items, "recentAlerts": alerts,
                             "windowMinutes": 5, "note": "M3 is checked by the health checker."},
                            "Monitoring metrics retrieved.")
