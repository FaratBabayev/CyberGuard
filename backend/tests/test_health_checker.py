"""The separate health checker (FR-25, FR-28a), tested with a fake HTTP transport and clock."""
from datetime import datetime, timezone
from typing import List

import httpx

from monitoring.health_checker import (FAILURES_BEFORE_ALERT, REQUEST_TIMEOUT_SECONDS,
                                       HealthChecker)

URL = "http://backend.test/health"
HEALTHY = {"success": True, "data": {"status": "ok", "backend": "ok", "database": "ok"}}
DB_DOWN = {"success": True, "data": {"status": "degraded", "backend": "ok", "database": "error"}}


class FakeSender:
    def __init__(self):
        self.messages: List[str] = []

    def send_alert(self, text: str) -> bool:
        self.messages.append(text)
        return True


class Backend:
    """A fake /health endpoint whose answer the test can change."""

    def __init__(self):
        self.mode = "healthy"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.mode == "healthy":
            return httpx.Response(200, json=HEALTHY)
        if self.mode == "db_down":
            return httpx.Response(503, json=DB_DOWN)
        if self.mode == "db_error_200":
            return httpx.Response(200, json=DB_DOWN)
        if self.mode == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        raise httpx.ConnectError("refused", request=request)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def make_checker():
    backend, sender, clock = Backend(), FakeSender(), FakeClock()
    checker = HealthChecker(URL, sender, transport=httpx.MockTransport(backend), clock=clock,
                            now=lambda: datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc))
    return checker, backend, sender, clock


def test_settings_match_the_proposal():
    assert FAILURES_BEFORE_ALERT == 3
    assert REQUEST_TIMEOUT_SECONDS == 5


def test_healthy_backend_sends_nothing():
    checker, _, sender, _ = make_checker()
    for _ in range(5):
        assert checker.run_once() is True
    assert sender.messages == []


def test_two_failures_send_nothing_three_send_an_alert():
    checker, backend, sender, _ = make_checker()
    backend.mode = "down"
    checker.run_once()
    checker.run_once()
    assert sender.messages == []
    checker.run_once()
    assert len(sender.messages) == 1
    assert sender.messages[0].startswith(
        "[ALERT][SYSTEM] M3 failed health checks = 3 in a row (threshold >= 3; since 2026-12-07 10:00:00 UTC")


def test_a_success_resets_the_count():
    checker, backend, sender, _ = make_checker()
    backend.mode = "down"
    checker.run_once()
    checker.run_once()
    backend.mode = "healthy"
    checker.run_once()
    backend.mode = "down"
    checker.run_once()
    checker.run_once()
    assert sender.messages == []


def test_every_failure_kind_counts():
    for mode in ("down", "timeout", "db_down", "db_error_200"):
        checker, backend, sender, _ = make_checker()
        backend.mode = mode
        for _ in range(3):
            assert checker.run_once() is False
        assert len(sender.messages) == 1, mode


def test_reasons_are_reported():
    checker, backend, _, _ = make_checker()
    backend.mode = "timeout"
    assert checker.check() == (False, "no answer within 5 seconds")
    backend.mode = "db_error_200"
    assert checker.check() == (False, "database reported unreachable")
    backend.mode = "db_down"
    assert checker.check() == (False, "HTTP 503")


def test_still_down_repeats_at_most_every_10_minutes():
    checker, backend, sender, clock = make_checker()
    backend.mode = "down"
    for _ in range(3):
        checker.run_once()
        clock.now += 60
    for _ in range(8):           # 8 more minutes down: no repeat
        checker.run_once()
        clock.now += 60
    assert len(sender.messages) == 1
    clock.now += 60              # now 10+ minutes after the first alert
    checker.run_once()
    assert len(sender.messages) == 2


def test_recovery_message_after_an_alert():
    checker, backend, sender, _ = make_checker()
    backend.mode = "down"
    for _ in range(3):
        checker.run_once()
    backend.mode = "healthy"
    checker.run_once()
    assert sender.messages[-1].startswith("[RESOLVED][SYSTEM] M3 failed health checks = 0")
    assert sender.messages[-1].endswith("Runbook: RUNBOOK.md#rb-03")
    checker.run_once()
    assert len(sender.messages) == 2  # no repeated "OK"
