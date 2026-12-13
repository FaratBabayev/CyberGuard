"""AI failures (FR-21): the analysis keeps working, the user sees "AI unavailable", the failure is logged.

GeminiClient is tested with a fake HTTP transport, so nothing here reaches the network.
"""
import json
from pathlib import Path

import httpx
import pytest

from backend.app.ai.gemini_client import AIUnavailable, GeminiClient
from backend.app.config import DEFAULT_AI_TIMEOUT_SECONDS, load_settings
from backend.app.db import connect
from database.init_db import apply_schema

from backend.tests.ai_fakes import FakeGemini, incident_ids, make_client, upload

FAKE_KEY = "test-key-not-real-123"


def gemini_with(handler) -> GeminiClient:
    return GeminiClient(FAKE_KEY, "gemini-test-model", timeout_seconds=20,
                        transport=httpx.MockTransport(handler))


def answer(text: str, **extra) -> dict:
    body = {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}
    body.update(extra)
    return body


# --- GeminiClient (no database) ---

def test_client_sends_key_in_header_and_model_in_url():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("x-goog-api-key")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=answer("ok"))

    assert gemini_with(handler).generate("system text", "user text") == "ok"
    assert seen["url"].endswith("/v1beta/models/gemini-test-model:generateContent")
    assert FAKE_KEY not in seen["url"]  # never in the URL, where it could end up in logs
    assert seen["key"] == FAKE_KEY
    assert seen["body"]["system_instruction"]["parts"][0]["text"] == "system text"
    assert seen["body"]["contents"][0]["parts"][0]["text"] == "user text"


def test_client_skips_thought_parts():
    body = {"candidates": [{"content": {"parts": [{"text": "thinking...", "thought": True},
                                                  {"text": "Final answer"}]}}]}
    assert gemini_with(lambda request: httpx.Response(200, json=body)).generate("s", "p") == "Final answer"


@pytest.mark.parametrize("handler, reason_start", [
    (lambda request: (_ for _ in ()).throw(httpx.ReadTimeout("slow", request=request)), "timeout"),
    (lambda request: (_ for _ in ()).throw(httpx.ConnectError("down", request=request)), "network"),
    (lambda request: httpx.Response(429, json={"error": {"status": "RESOURCE_EXHAUSTED"}}),
     "http_429: RESOURCE_EXHAUSTED"),
    (lambda request: httpx.Response(500, text="oops"), "http_500"),
    (lambda request: httpx.Response(200, text="not json"), "bad_response"),
    (lambda request: httpx.Response(200, json={"candidates": []}), "bad_response"),
    (lambda request: httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}), "blocked"),
    (lambda request: httpx.Response(200, json={"candidates": [{"content": {"parts": []},
                                                               "finishReason": "MAX_TOKENS"}]}),
     "bad_response: empty answer"),
])
def test_client_turns_every_problem_into_ai_unavailable(handler, reason_start):
    with pytest.raises(AIUnavailable) as caught:
        gemini_with(handler).generate("s", "p")
    assert caught.value.reason.startswith(reason_start)
    assert FAKE_KEY not in caught.value.reason


def test_missing_key_makes_no_network_call():
    def handler(request):
        raise AssertionError("no request may be sent without an API key")

    client = GeminiClient(None, "gemini-test-model", transport=httpx.MockTransport(handler))
    assert client.configured is False
    with pytest.raises(AIUnavailable, match="not_configured"):
        client.generate("s", "p")


def test_default_timeout_is_20_seconds(tmp_path: Path):
    assert DEFAULT_AI_TIMEOUT_SECONDS == 20
    settings = load_settings(env_file=None, environ={"DATABASE_URL": "postgresql://u@h/db_test"})
    assert settings.ai_timeout_seconds == 20
    assert settings.gemini_api_key is None
    secret = load_settings(env_file=None, environ={"DATABASE_URL": "postgresql://u@h/db_test",
                                                   "GEMINI_API_KEY": FAKE_KEY})
    assert FAKE_KEY not in repr(secret)


# --- Endpoints when AI fails (database) ---

@pytest.fixture
def db_url(empty_test_schema: str) -> str:
    apply_schema(empty_test_schema)
    return empty_test_schema


def test_ai_failure_returns_503_keeps_the_incident_and_logs_it(db_url: str, tmp_path: Path):
    client = make_client(db_url, tmp_path, FakeGemini(fail_reason="timeout: no answer within 20 seconds"))
    analysis_id = upload(client, "auth_sample.log")["analysisId"]
    incident_id = incident_ids(client, analysis_id)[0]

    response = client.post(f"/api/v1/incidents/{incident_id}/explanation")

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "AI_UNAVAILABLE"
    assert "incidents and evidence are still available" in error["message"]
    assert error["details"][0]["message"].startswith("timeout")
    log_text = "".join(path.read_text(encoding="utf-8") for path in (tmp_path / "logs").glob("*.log"))
    assert "AI request failed for incident" in log_text and "timeout" in log_text  # FR-23

    # Everything else still works (FR-21).
    assert client.get(f"/api/v1/incidents/{incident_id}").status_code == 200
    assert client.get(f"/api/v1/analyses/{analysis_id}").status_code == 200
    assert client.get(f"/api/v1/incidents/{incident_id}/explanation").json()["data"]["explanation"] is None

    with connect(db_url) as connection:
        status, content = connection.execute(
            "SELECT status, content FROM ai_outputs WHERE incident_id = %s", (incident_id,)).fetchone()
    assert status == "unavailable" and content is None


def test_summary_failure_returns_503_and_keeps_the_analysis(db_url: str, tmp_path: Path):
    client = make_client(db_url, tmp_path, FakeGemini(fail_reason="http_503: UNAVAILABLE"))
    analysis_id = upload(client, "web_access_sample.log")["analysisId"]
    response = client.post(f"/api/v1/analyses/{analysis_id}/summary")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "AI_UNAVAILABLE"
    assert client.get(f"/api/v1/analyses/{analysis_id}").status_code == 200


def test_server_without_api_key_says_ai_is_not_configured(db_url: str, tmp_path: Path):
    def handler(request):
        raise AssertionError("no request may be sent without an API key")

    unconfigured = GeminiClient(None, "gemini-test-model", transport=httpx.MockTransport(handler))
    client = make_client(db_url, tmp_path, unconfigured)
    incident_id = incident_ids(client, upload(client, "auth_sample.log")["analysisId"])[0]

    response = client.post(f"/api/v1/incidents/{incident_id}/explanation")
    assert response.status_code == 503
    assert "not configured" in response.json()["error"]["message"]


def test_api_key_never_appears_in_logs(db_url: str, tmp_path: Path):
    def handler(request):
        return httpx.Response(401, json={"error": {"status": "UNAUTHENTICATED"}})

    client = make_client(db_url, tmp_path, gemini_with(handler))
    incident_id = incident_ids(client, upload(client, "auth_sample.log")["analysisId"])[0]
    assert client.post(f"/api/v1/incidents/{incident_id}/explanation").status_code == 503
    log_text = "".join(path.read_text(encoding="utf-8") for path in (tmp_path / "logs").glob("*.log"))
    assert "http_401" in log_text
    assert FAKE_KEY not in log_text


def test_duration_attempts_and_reason_are_stored_for_every_ai_call(db_url: str, tmp_path: Path):
    """The AI metrics (response time, fallback rate) are computed from these stored values."""
    fake = FakeGemini()
    client = make_client(db_url, tmp_path, fake)
    incident_id = incident_ids(client, upload(client, "auth_sample.log")["analysisId"])[0]
    client.post(f"/api/v1/incidents/{incident_id}/explanation")
    fake.fail_reason = "http_500: INTERNAL"
    client.post(f"/api/v1/incidents/{incident_id}/explanation")

    with connect(db_url) as connection:
        rows = connection.execute("SELECT status, latency_ms, attempts, failure_reason FROM ai_outputs "
                                  "ORDER BY id").fetchall()
    assert rows[0][0] == "success" and rows[0][1] >= 0 and rows[0][2] >= 1 and rows[0][3] is None
    assert rows[1][0] != "success" and rows[1][1] >= 0 and rows[1][3].startswith("http_500")
