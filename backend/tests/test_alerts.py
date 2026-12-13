"""Telegram alert rules (FR-22, FR-26, FR-27, FR-28a, FR-28b) and the Telegram sender (FR-29).

A fake sender records messages, so no test talks to Telegram.
"""
import json
import logging
from pathlib import Path
from typing import List

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.alerts.rules import AlertService
from backend.app.alerts.telegram import MAX_MESSAGE_LENGTH, TelegramSender
from backend.app.config import Settings, load_settings
from backend.app.db import connect
from backend.app.main import create_app
from backend.tests.ai_fakes import FakeGemini, SAMPLES, incident_ids
from backend.tests.auth_helpers import signed_in_client
from database.init_db import apply_schema

FAKE_TOKEN = "123456:TEST-token-not-real"


class FakeSender:
    configured = True

    def __init__(self, accept: bool = True):
        self.accept = accept
        self.messages: List[str] = []

    def send_alert(self, text: str) -> bool:
        self.messages.append(text)
        return self.accept


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make_app(database_url: str, tmp_path: Path, sender: FakeSender, clock: FakeClock = None):
    settings = Settings(database_url=database_url, log_dir=tmp_path / "logs",
                        upload_dir=tmp_path / "uploads")
    app = create_app(settings)
    app.state.alerts = AlertService(sender, database_url=database_url,
                                    clock=clock or FakeClock(), run_in_background=False)
    return app


def upload(client: TestClient, name: str) -> dict:
    path = SAMPLES / name
    response = client.post("/api/v1/analyses", files={"file": (path.name, path.read_bytes(), "text/plain")})
    assert response.status_code == 201, response.text
    return response.json()["data"]


@pytest.fixture
def db_url(empty_test_schema: str) -> str:
    apply_schema(empty_test_schema)
    return empty_test_schema


# --- FR-22 + FR-28b: Critical incidents ---

def test_each_new_critical_incident_sends_one_alert_with_the_required_fields(db_url, tmp_path):
    sender = FakeSender()
    client = signed_in_client(make_app(db_url, tmp_path, sender))
    result = upload(client, "auth_sample.log")

    assert len(result["criticalIncidentIds"]) == 2
    assert len(sender.messages) == 2  # two Critical incidents in the same minute -> two alerts
    for incident_id, message in zip(sorted(result["criticalIncidentIds"]), sorted(sender.messages)):
        assert message.startswith(f"[ALERT][BUSINESS] FR-22 Critical incident #{incident_id} ")
        assert "Runbook: RUNBOOK.md#rb-07" in message
        assert f"Analysis ID: {result['analysisId']}" in message
        assert "Severity: Critical" in message
        assert " UTC" in message  # detection time
    assert any("FAILED_LOGIN_BURST" in message for message in sender.messages)
    assert any("LOGIN_SUCCESS_AFTER_FAILURES" in message for message in sender.messages)


def test_low_severity_incidents_send_no_alert(db_url, tmp_path):
    sender = FakeSender()
    client = signed_in_client(make_app(db_url, tmp_path, sender))
    upload(client, "web_access_sample.log")  # one Low incident
    assert sender.messages == []


def test_same_incident_id_is_alerted_only_once(db_url, tmp_path):
    sender = FakeSender()
    app = make_app(db_url, tmp_path, sender)
    result = upload(signed_in_client(app), "auth_sample.log")
    app.state.alerts.notify_critical_incidents(result["criticalIncidentIds"])  # again
    app.state.alerts.notify_critical_incidents(result["criticalIncidentIds"])  # and again
    assert len(sender.messages) == 2

    with connect(db_url) as connection:
        count, = connection.execute(
            "SELECT count(*) FROM sent_alerts WHERE alert_type = 'CRITICAL_INCIDENT'").fetchone()
    assert count == 2


def test_cooldown_does_not_block_other_critical_incidents(db_url, tmp_path):
    sender = FakeSender()
    client = signed_in_client(make_app(db_url, tmp_path, sender))
    upload(client, "auth_sample.log")
    upload(client, "auth_sample.log")  # a second analysis: two new Critical incident IDs
    assert len(sender.messages) == 4


def test_failed_send_is_not_marked_as_sent(db_url, tmp_path):
    sender = FakeSender(accept=False)
    app = make_app(db_url, tmp_path, sender)
    result = upload(signed_in_client(app), "auth_sample.log")
    with connect(db_url) as connection:
        count, = connection.execute("SELECT count(*) FROM sent_alerts").fetchone()
    assert count == 0  # so a later retry is still possible

    sender.accept = True
    app.state.alerts.notify_critical_incidents(result["criticalIncidentIds"])
    assert len([m for m in sender.messages if m.startswith("[ALERT]")]) == 4  # 2 failed + 2 sent


# --- FR-26: HTTP 500 errors ---

def boom_app(db_url, tmp_path, sender, clock):
    app = make_app(db_url, tmp_path, sender, clock)

    def boom():
        raise RuntimeError("simulated failure")

    app.add_api_route("/api/v1/test-boom", boom)
    # Move it before the frontend mount at "/", which would otherwise answer first.
    app.router.routes.insert(0, app.router.routes.pop())
    return TestClient(app, raise_server_exceptions=False)


def test_four_500_errors_send_nothing_five_send_one_alert(db_url, tmp_path):
    sender, clock = FakeSender(), FakeClock()
    client = boom_app(db_url, tmp_path, sender, clock)

    for _ in range(4):
        assert client.get("/api/v1/test-boom").status_code == 500
        clock.now += 30
    assert sender.messages == []

    client.get("/api/v1/test-boom")
    assert len(sender.messages) == 1
    assert sender.messages[0].startswith(
        "[ALERT][SYSTEM] FR-26 unhandled HTTP 500 errors = 5 in 5 min (threshold >= 5; "
        "latest: RuntimeError in /api/v1/test-boom). Runbook: RUNBOOK.md#rb-08")

    client.get("/api/v1/test-boom")  # 6th error: within the 10-minute cooldown
    assert len(sender.messages) == 1


def test_500_errors_older_than_5_minutes_do_not_count(db_url, tmp_path):
    sender, clock = FakeSender(), FakeClock()
    client = boom_app(db_url, tmp_path, sender, clock)
    for _ in range(4):
        client.get("/api/v1/test-boom")
    clock.now += 5 * 60 + 1  # the first four are now outside the window
    client.get("/api/v1/test-boom")
    assert sender.messages == []


def test_handled_errors_like_404_and_400_are_not_counted(db_url, tmp_path):
    sender, clock = FakeSender(), FakeClock()
    client = boom_app(db_url, tmp_path, sender, clock)
    for _ in range(6):
        client.get("/api/v1/incidents/999999")
        client.get("/api/v1/incidents?severity=Bad")
    assert sender.messages == []


def test_500_burst_alert_repeats_after_10_minutes(db_url, tmp_path):
    sender, clock = FakeSender(), FakeClock()
    client = boom_app(db_url, tmp_path, sender, clock)
    for _ in range(5):
        client.get("/api/v1/test-boom")
    clock.now += 10 * 60 + 1
    for _ in range(5):
        client.get("/api/v1/test-boom")
    assert len(sender.messages) == 2


# --- FR-27: AI failures in a row ---

def test_three_ai_failures_in_a_row_send_one_alert(db_url, tmp_path):
    sender = FakeSender()
    app = make_app(db_url, tmp_path, sender)
    app.state.ai_client = FakeGemini(fail_reason="timeout: no answer within 20 seconds")
    client = signed_in_client(app)
    incident_id = incident_ids(client, upload(client, "web_access_sample.log")["analysisId"])[0]

    for _ in range(2):
        response = client.post(f"/api/v1/incidents/{incident_id}/explanation")
        assert response.json()["data"]["explanation"]["source"] == "fallback"
    assert sender.messages == []
    client.post(f"/api/v1/incidents/{incident_id}/explanation")
    assert len(sender.messages) == 1
    assert sender.messages[0].startswith(
        "[ALERT][AI] FR-27 Gemini failures in a row = 3 (threshold >= 3; "
        "last error: timeout: no answer within 20 seconds). Analyses still work without AI. "
        "Runbook: RUNBOOK.md#rb-09")

    client.post(f"/api/v1/incidents/{incident_id}/explanation")  # 4th: within cooldown
    assert len(sender.messages) == 1


def test_a_success_resets_the_ai_failure_count(db_url, tmp_path):
    sender = FakeSender()
    app = make_app(db_url, tmp_path, sender)
    fake = FakeGemini(fail_reason="http_503: UNAVAILABLE")
    app.state.ai_client = fake
    client = signed_in_client(app)
    incident_id = incident_ids(client, upload(client, "web_access_sample.log")["analysisId"])[0]
    explain = f"/api/v1/incidents/{incident_id}/explanation"

    client.post(explain)
    client.post(explain)
    fake.fail_reason = None
    assert client.post(explain).status_code == 200
    fake.fail_reason = "http_503: UNAVAILABLE"
    client.post(explain)
    client.post(explain)
    assert sender.messages == []


def test_missing_api_key_is_not_counted_as_an_ai_failure(db_url, tmp_path):
    sender = FakeSender()
    app = make_app(db_url, tmp_path, sender)
    app.state.ai_client = FakeGemini(fail_reason="not_configured: GEMINI_API_KEY is not set")
    client = signed_in_client(app)
    incident_id = incident_ids(client, upload(client, "web_access_sample.log")["analysisId"])[0]
    for _ in range(4):
        client.post(f"/api/v1/incidents/{incident_id}/explanation")
    assert sender.messages == []


# --- Telegram sender (no network) ---

def telegram_with(handler) -> TelegramSender:
    return TelegramSender(FAKE_TOKEN, "-100123", transport=httpx.MockTransport(handler))


def test_sender_posts_chat_id_and_text():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True, "result": {}})

    assert telegram_with(handler).send_alert("hello team") is True
    assert seen["path"] == f"/bot{FAKE_TOKEN}/sendMessage"
    assert seen["body"]["chat_id"] == "-100123"
    assert seen["body"]["text"] == "hello team"


def test_sender_cuts_messages_to_telegram_limit():
    seen = {}

    def handler(request):
        seen["text"] = json.loads(request.content)["text"]
        return httpx.Response(200, json={"ok": True})

    telegram_with(handler).send_alert("x" * 5000)
    assert len(seen["text"]) == MAX_MESSAGE_LENGTH


@pytest.mark.parametrize("handler", [
    lambda request: httpx.Response(401, json={"ok": False, "description": "Unauthorized"}),
    lambda request: httpx.Response(200, json={"ok": False}),
    lambda request: (_ for _ in ()).throw(httpx.ConnectTimeout("slow", request=request)),
])
def test_sender_returns_false_and_never_raises(handler):
    assert telegram_with(handler).send_alert("hello") is False


def test_unconfigured_sender_makes_no_request():
    def handler(request):
        raise AssertionError("no request may be sent without a token and chat ID")

    sender = TelegramSender(None, None, transport=httpx.MockTransport(handler))
    assert sender.configured is False
    assert sender.send_alert("hello") is False


def test_token_never_appears_in_logs_or_repr(caplog):
    def handler(request):
        return httpx.Response(500, text="error")

    with caplog.at_level(logging.DEBUG):  # even with every logger at DEBUG
        sender = telegram_with(handler)
        sender.send_alert("hello")
        telegram_with(lambda request: httpx.Response(200, json={"ok": True})).send_alert("hello")
    assert FAKE_TOKEN not in caplog.text
    assert FAKE_TOKEN not in repr(sender)


def test_settings_read_telegram_values_and_hide_them():
    settings = load_settings(env_file=None, environ={
        "DATABASE_URL": "postgresql://u@h/db_test",
        "TELEGRAM_BOT_TOKEN": FAKE_TOKEN, "TELEGRAM_CHAT_ID": "-100123"})
    assert settings.telegram_bot_token == FAKE_TOKEN
    assert settings.telegram_chat_id == "-100123"
    assert FAKE_TOKEN not in repr(settings)


def test_wrong_gemini_model_counts_as_an_ai_failure(db_url, tmp_path):
    """Live trigger in RUNBOOK.md: a wrong GEMINI_MODEL makes Gemini answer HTTP 404."""
    sender = FakeSender()
    app = make_app(db_url, tmp_path, sender)
    app.state.ai_client = FakeGemini(fail_reason="http_404: NOT_FOUND")
    client = signed_in_client(app)
    incident_id = incident_ids(client, upload(client, "web_access_sample.log")["analysisId"])[0]
    for _ in range(3):
        response = client.post(f"/api/v1/incidents/{incident_id}/explanation")
        assert response.json()["data"]["explanation"]["source"] == "fallback"
    assert len(sender.messages) == 1 and "http_404" in sender.messages[0]
