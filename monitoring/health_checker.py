"""Separate health checker for the CyberGuard backend (FR-25).

An endpoint cannot report its own health when the whole server is down, so this small
script runs outside the backend, ideally on another computer (D-08). Every 60 seconds it
calls GET /health with a 5-second timeout. A missing answer, an error status or a database
reported as unreachable counts as a failed check. After 3 failed checks in a row it sends
a Telegram alert itself. While the backend stays down it repeats the alert at most once
every 10 minutes (FR-28a), and it sends one message when the backend is back.

Run it (from the project folder, with the virtual environment active):
    python -m monitoring.health_checker                 # checks every 60 s until Ctrl+C
    python -m monitoring.health_checker --once          # one check, then exit
    python -m monitoring.health_checker --url http://192.168.1.20:8000/health

Settings come from environment variables or .env: HEALTH_CHECK_URL,
HEALTH_CHECK_INTERVAL_SECONDS, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID.
It needs no database settings.
"""
import argparse
import logging
import os
import time
from datetime import datetime, timezone
from typing import Callable, Optional, Tuple

import httpx
from dotenv import load_dotenv

from backend.app.alerts.telegram import TelegramSender

DEFAULT_URL = "http://127.0.0.1:8000/health"
DEFAULT_INTERVAL_SECONDS = 60
REQUEST_TIMEOUT_SECONDS = 5
FAILURES_BEFORE_ALERT = 3
REPEAT_ALERT_SECONDS = 10 * 60

logger = logging.getLogger("cyberguard.health_checker")


def _utc_text(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


class HealthChecker:
    def __init__(self, url: str, sender, transport: Optional[httpx.BaseTransport] = None,
                 clock: Callable[[], float] = time.monotonic,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.url = url
        self.sender = sender  # anything with send_alert(text) -> bool
        self._transport = transport
        self._clock = clock
        self._now = now
        self.failures_in_a_row = 0
        self.first_failure_at: Optional[datetime] = None
        self.alert_active = False
        self._last_alert_clock: Optional[float] = None

    def check(self) -> Tuple[bool, str]:
        """Call /health once. Returns (healthy, short reason)."""
        try:
            with httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS, transport=self._transport) as client:
                response = client.get(self.url)
        except httpx.TimeoutException:
            return False, f"no answer within {REQUEST_TIMEOUT_SECONDS} seconds"
        except httpx.HTTPError as error:
            return False, f"cannot connect ({type(error).__name__})"

        if response.status_code != 200:
            return False, f"HTTP {response.status_code}"
        try:
            data = response.json().get("data") or {}
        except ValueError:
            return False, "answer is not JSON"
        if data.get("database") != "ok":
            return False, "database reported unreachable"
        if data.get("status") != "ok":
            return False, f"status {data.get('status')!r}"
        return True, "ok"

    def run_once(self) -> bool:
        """One check plus the alert decision. Returns True when the backend is healthy."""
        healthy, reason = self.check()
        if healthy:
            if self.alert_active:
                self.sender.send_alert(f"[RESOLVED][SYSTEM] M3 failed health checks = 0 (threshold >= "
                                       f"{FAILURES_BEFORE_ALERT}). Backend responding again, down since "
                                       f"{_utc_text(self.first_failure_at)}. Runbook: RUNBOOK.md#rb-03")
                logger.info("Backend recovered")
            elif self.failures_in_a_row:
                logger.info("Backend healthy again after %d failed check(s)", self.failures_in_a_row)
            self.failures_in_a_row = 0
            self.first_failure_at = None
            self.alert_active = False
            self._last_alert_clock = None
            return True

        self.failures_in_a_row += 1
        if self.first_failure_at is None:
            self.first_failure_at = self._now()
        logger.warning("Health check failed (%d in a row): %s", self.failures_in_a_row, reason)

        if self.failures_in_a_row >= FAILURES_BEFORE_ALERT and self._may_alert():
            message = (f"[ALERT][SYSTEM] M3 failed health checks = {self.failures_in_a_row} in a row "
                       f"(threshold >= {FAILURES_BEFORE_ALERT}; since {_utc_text(self.first_failure_at)}; "
                       f"last: {reason}). Runbook: RUNBOOK.md#rb-03")
            if self.sender.send_alert(message):
                self.alert_active = True
                self._last_alert_clock = self._clock()
                logger.warning("Backend-down alert sent")
        return False

    def _may_alert(self) -> bool:
        """At most one backend-down alert per 10 minutes while it stays down (FR-28a)."""
        if self._last_alert_clock is None:
            return True
        return self._clock() - self._last_alert_clock >= REPEAT_ALERT_SECONDS


def main(argv=None) -> None:
    load_dotenv()  # reads .env from the current folder, if there is one
    parser = argparse.ArgumentParser(description="CyberGuard health checker (FR-25)")
    parser.add_argument("--url", default=os.environ.get("HEALTH_CHECK_URL", DEFAULT_URL))
    parser.add_argument("--interval", type=int,
                        default=int(os.environ.get("HEALTH_CHECK_INTERVAL_SECONDS", DEFAULT_INTERVAL_SECONDS)))
    parser.add_argument("--once", action="store_true", help="run one check and exit")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    sender = TelegramSender(os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID"))
    checker = HealthChecker(args.url, sender)
    logger.info("Checking %s every %d seconds (Telegram %s)", args.url, args.interval,
                "configured" if sender.configured else "not configured: alerts only logged")

    if args.once:
        healthy = checker.run_once()
        logger.info("Backend is %s", "healthy" if healthy else "NOT healthy")
        return
    try:
        while True:
            checker.run_once()
            time.sleep(args.interval)
    except KeyboardInterrupt:
        logger.info("Health checker stopped")


if __name__ == "__main__":
    main()
