"""When the backend sends a Telegram alert.

FR-22   A Critical incident is created        -> once per incident ID (FR-28b)
FR-26   5 unhandled HTTP 500 errors in 5 min  -> at most once per 10 minutes (FR-28a)
FR-27   3 AI requests in a row fail/time out  -> at most once per 10 minutes (FR-28a)
M1-M6   metric thresholds (monitoring/)       -> at most once per 10 minutes per metric, then [RESOLVED]
(FR-25, the backend being down, is detected by monitoring/health_checker.py.)

Every message says: category, metric or rule, value, threshold, and the runbook section
(RUNBOOK.md), for example
    [ALERT][SYSTEM] M2 5xx error rate = 62 % (threshold > 5 %, last 5 min). Runbook: RUNBOOK.md#rb-02

Sending runs in a background thread, so a slow Telegram never slows down an upload or an
error response. Alerting problems are logged and never break the request (tests turn the
background thread off so they can check the result directly).
"""
import logging
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Callable, Deque, Iterable, Optional, Tuple

from backend.app.alerts.cooldown import Cooldown
from backend.app.db import connect
from backend.app.monitoring.thresholds import EVENT_RUNBOOKS, format_value
from backend.app.repositories import alerts_repo, incidents_repo

RUNBOOK = "RUNBOOK.md"

logger = logging.getLogger("cyberguard.alerts")

SERVER_ERROR_LIMIT = 5             # FR-26
SERVER_ERROR_WINDOW_SECONDS = 5 * 60
AI_FAILURE_LIMIT = 3               # FR-27
# These AI outcomes made no request to Gemini, so they are not "AI API failures".
AI_REASONS_NOT_COUNTED = ("not_configured", "unsafe_payload")


def _utc_text(moment: Optional[datetime]) -> str:
    if moment is None:
        return "unknown time"
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def critical_incident_message(incident: dict) -> str:
    if incident["incident_type"] == "LOGIN_SUCCESS_AFTER_FAILURES":
        rule = "always Critical (FR-06d: successful login after failures)"
    else:
        rule = f"peak count {incident['peak_count']} (threshold >= 50, FR-09a)"
    return (f"[ALERT][BUSINESS] FR-22 Critical incident #{incident['id']} "
            f"{incident['incident_type']} = {rule}. Severity: {incident['severity']}. "
            f"Detected {_utc_text(incident['created_at'])}. Analysis ID: {incident['analysis_id']}. "
            f"Runbook: {RUNBOOK}#{EVENT_RUNBOOKS['CRITICAL_INCIDENT']}")


def server_errors_message(count: int, error_type: str, endpoint: str) -> str:
    return (f"[ALERT][SYSTEM] FR-26 unhandled HTTP 500 errors = {count} in 5 min "
            f"(threshold >= {SERVER_ERROR_LIMIT}; latest: {error_type} in {endpoint}). "
            f"Runbook: {RUNBOOK}#{EVENT_RUNBOOKS['HTTP_500_BURST']}")


def ai_failures_message(count: int, last_error: str) -> str:
    return (f"[ALERT][AI] FR-27 Gemini failures in a row = {count} (threshold >= {AI_FAILURE_LIMIT}; "
            f"last error: {last_error}). Analyses still work without AI. "
            f"Runbook: {RUNBOOK}#{EVENT_RUNBOOKS['AI_FAILURES']}")


def metric_message(item: dict, resolved: bool) -> str:
    """Metric, value, threshold and runbook section (MONITORING.md). Used for breach and recovery."""
    tag = "[RESOLVED]" if resolved else "[ALERT]"
    value = format_value(item["value"], item["unit"]) if item["value"] is not None else "no data"
    window = f", {item['window']}" if item.get("window") else ""
    if resolved:
        return (f"{tag}[{item['category']}] {item['id']} {item['name']} = {value} "
                f"(threshold {item['comparator']} {format_value(item['threshold'], item['unit'])}"
                f"{window}). Back under the threshold. Runbook: {item['runbook']}")
    return (f"{tag}[{item['category']}] {item['id']} {item['name']} = {value} "
            f"(threshold {item['comparator']} {format_value(item['threshold'], item['unit'])}"
            f"{window}). Runbook: {item['runbook']}")


class AlertService:
    def __init__(self, sender, database_url: Optional[str] = None,
                 clock: Callable[[], float] = time.monotonic, run_in_background: bool = True):
        self.sender = sender  # anything with send_alert(text) -> bool
        self.database_url = database_url
        self.cooldown = Cooldown(clock=clock)
        self._clock = clock
        self._background = run_in_background
        self._lock = threading.Lock()
        self._server_errors: Deque[Tuple[float, str, str]] = deque()
        self._ai_failures_in_a_row = 0

    # --- helpers ---

    def _run(self, job: Callable[[], None]) -> None:
        if self._background:
            threading.Thread(target=self._run_now, args=(job,), daemon=True).start()
        else:
            self._run_now(job)

    def _run_now(self, job: Callable[[], None]) -> None:
        try:
            job()
        except Exception as error:  # an alert problem must never break the app
            logger.error("Alert job failed (%s)", type(error).__name__)

    def _send_operational(self, category: str, key: str, text: str) -> None:
        """Send an operational alert unless one of this category was sent in the last 10 minutes."""
        if not self.cooldown.try_acquire(category):
            logger.info("Alert %s suppressed (cooldown)", category)
            return

        def job():
            if not self.sender.send_alert(text):
                self.cooldown.release(category)
                return
            logger.info("Alert %s sent", category)
            self._record_history(category, key)

        self._run(job)

    def _record_history(self, alert_type: str, key: str, **details) -> None:
        if not self.database_url:
            return
        try:
            with connect(self.database_url) as connection:
                alerts_repo.record_alert(connection, alert_type, key, **details)
        except Exception as error:  # history only; the alert itself was sent
            logger.warning("Could not record alert history (%s)", type(error).__name__)

    # --- M1-M6: metric thresholds (MONITORING.md) ---

    def metric_breach(self, item: dict) -> None:
        """Send [ALERT] once per metric per 10 minutes while it stays breached (FR-28a)."""
        key = f"metric:{item['id']}"
        if not self.cooldown.try_acquire(key):
            logger.info("Alert %s suppressed (cooldown)", key)
            return
        text = metric_message(item, resolved=False)

        def job():
            if not self.sender.send_alert(text):
                self.cooldown.release(key)
                return
            logger.warning("Metric alert sent: %s", item["id"])
            self._record_history("METRIC_BREACH", key, metric=item["id"], value=item["value"],
                                 threshold=item["threshold"], message=text)

        self._run(job)

    def metric_resolved(self, item: dict) -> None:
        """One [RESOLVED] message when a breached metric is back under its threshold."""
        key = f"metric:{item['id']}"
        text = metric_message(item, resolved=True)

        def job():
            if self.sender.send_alert(text):
                logger.info("Metric resolved: %s", item["id"])
                self._record_history("METRIC_RESOLVED", key, metric=item["id"], value=item["value"],
                                     threshold=item["threshold"], message=text)

        self._run(job)

    # --- FR-22 + FR-28b: Critical incidents ---

    def notify_critical_incidents(self, incident_ids: Iterable[int]) -> None:
        ids = list(incident_ids)
        if ids:
            self._run(lambda: self._send_critical(ids))

    def _send_critical(self, incident_ids: list) -> None:
        for incident_id in incident_ids:
            with connect(self.database_url) as connection:
                incident = incidents_repo.get_incident(connection, incident_id)
                if incident is None or incident["severity"] != "Critical":
                    continue
                if not alerts_repo.claim_critical_alert(connection, incident_id):
                    logger.info("Critical alert for incident %s already sent", incident_id)
                    continue
            # The claim is committed before sending, so two threads can never both send it.
            if self.sender.send_alert(critical_incident_message(incident)):
                logger.info("Critical alert sent for incident %s", incident_id)
            else:
                with connect(self.database_url) as connection:
                    alerts_repo.release_critical_alert(connection, incident_id)

    # --- FR-26: unhandled HTTP 500 errors ---

    def record_server_error(self, error_type: str, endpoint: str) -> None:
        now = self._clock()
        with self._lock:
            self._server_errors.append((now, error_type, endpoint))
            while self._server_errors and now - self._server_errors[0][0] > SERVER_ERROR_WINDOW_SECONDS:
                self._server_errors.popleft()
            count = len(self._server_errors)
        if count >= SERVER_ERROR_LIMIT:
            self._send_operational("HTTP_500_BURST", "http_500_burst",
                                   server_errors_message(count, error_type, endpoint))

    # --- FR-27: AI failures in a row ---

    def record_ai_result(self, succeeded: bool, reason: Optional[str] = None) -> None:
        if not succeeded and reason and reason.startswith(AI_REASONS_NOT_COUNTED):
            return  # no request was made to Gemini
        with self._lock:
            if succeeded:
                self._ai_failures_in_a_row = 0
                return
            self._ai_failures_in_a_row += 1
            count = self._ai_failures_in_a_row
        if count >= AI_FAILURE_LIMIT:
            self._send_operational("AI_FAILURES", "ai_failures",
                                   ai_failures_message(count, reason or "unknown"))
