"""AI failures (FR-21): the analysis keeps working, the user gets a labelled rule-based fallback,
the failure is logged and stored with its reason. Retry rules: ai/runner.py.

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


def test_ai_failure_returns_a_labelled_fallback_keeps_the_incident_and_logs_it(db_url: str, tmp_path: Path):
    client = make_client(db_url, tmp_path, FakeGemini(fail_reason="timeout: no answer within 20 seconds"))
    analysis_id = upload(client, "auth_sample.log")["analysisId"]
    incident_id = incident_ids(client, analysis_id)[0]

    response = client.post(f"/api/v1/incidents/{incident_id}/explanation")

    assert response.status_code == 200
    explanation = response.json()["data"]["explanation"]
    assert explanation["source"] == "fallback"
    assert explanation["label"] == "Fallback (AI unavailable)"
    assert explanation["reason"] == "Gemini did not answer in time."
    assert "Investigation steps:" in explanation["text"]
    assert "a rule-based explanation is shown" in response.json()["message"]
    log_text = "".join(path.read_text(encoding="utf-8") for path in (tmp_path / "logs").glob("*.log"))
    assert "AI request failed for incident" in log_text and "timeout" in log_text  # FR-23

    # Everything else still works (FR-21).
    assert client.get(f"/api/v1/incidents/{incident_id}").status_code == 200
    assert client.get(f"/api/v1/analyses/{analysis_id}").status_code == 200

    with connect(db_url) as connection:
        status, content, reason = connection.execute(
            "SELECT status, content, failure_reason FROM ai_outputs WHERE incident_id = %s",
            (incident_id,)).fetchone()
    assert status == "fallback" and content == explanation["text"] and reason.startswith("timeout")


def test_saved_fallback_is_shown_again_after_a_reload(db_url: str, tmp_path: Path):
    client = make_client(db_url, tmp_path, FakeGemini(fail_reason="http_503: UNAVAILABLE"))
    incident_id = incident_ids(client, upload(client, "auth_sample.log")["analysisId"])[0]
    created = client.post(f"/api/v1/incidents/{incident_id}/explanation").json()["data"]["explanation"]
    reloaded = client.get(f"/api/v1/incidents/{incident_id}/explanation").json()["data"]["explanation"]
    assert reloaded == created and reloaded["source"] == "fallback"


def test_summary_failure_returns_a_fallback_with_the_database_counts(db_url: str, tmp_path: Path):
    client = make_client(db_url, tmp_path, FakeGemini(fail_reason="http_503: UNAVAILABLE"))
    analysis_id = upload(client, "auth_sample.log")["analysisId"]
    response = client.post(f"/api/v1/analyses/{analysis_id}/summary")
    assert response.status_code == 200
    summary = response.json()["data"]["summary"]
    assert summary["source"] == "fallback"
    assert summary["text"].splitlines()[0] == "Incidents: Critical 2, High 0, Medium 0, Low 1."
    assert client.get(f"/api/v1/analyses/{analysis_id}").status_code == 200


def test_server_without_api_key_says_ai_is_not_configured(db_url: str, tmp_path: Path):
    def handler(request):
        raise AssertionError("no request may be sent without an API key")

    unconfigured = GeminiClient(None, "gemini-test-model", transport=httpx.MockTransport(handler))
    client = make_client(db_url, tmp_path, unconfigured)
    incident_id = incident_ids(client, upload(client, "auth_sample.log")["analysisId"])[0]

    response = client.post(f"/api/v1/incidents/{incident_id}/explanation")
    assert response.status_code == 200
    explanation = response.json()["data"]["explanation"]
    assert explanation["source"] == "fallback" and "not configured" in explanation["reason"]
    assert explanation["attempts"] == 0


def test_api_key_never_appears_in_logs(db_url: str, tmp_path: Path):
    def handler(request):
        return httpx.Response(401, json={"error": {"status": "UNAUTHENTICATED"}})

    client = make_client(db_url, tmp_path, gemini_with(handler))
    incident_id = incident_ids(client, upload(client, "auth_sample.log")["analysisId"])[0]
    assert client.post(f"/api/v1/incidents/{incident_id}/explanation").status_code == 200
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


# --- Retry and fallback rules (AI-4) ---

def _explain(db_url, tmp_path, fake):
    client = make_client(db_url, tmp_path, fake)
    incident_id = incident_ids(client, upload(client, "auth_sample.log")["analysisId"])[0]
    return client.post(f"/api/v1/incidents/{incident_id}/explanation").json()["data"]["explanation"]


def test_bad_format_then_good_answer_is_a_success_after_two_attempts(db_url, tmp_path):
    fake = FakeGemini(answers=["just one sentence without the headings"])
    explanation = _explain(db_url, tmp_path, fake)
    assert explanation["source"] == "ai" and explanation["attempts"] == 2
    assert len(fake.prompts) == 2


@pytest.mark.parametrize("reason", ["http_429: RESOURCE_EXHAUSTED", "http_404: NOT_FOUND",
                                    "http_400: INVALID_ARGUMENT", "blocked: SAFETY",
                                    "not_configured: GEMINI_API_KEY is not set"])
def test_no_retry_when_retrying_cannot_help(db_url, tmp_path, reason):
    fake = FakeGemini(fail_reason=reason)
    explanation = _explain(db_url, tmp_path, fake)
    assert explanation["source"] == "fallback" and explanation["attempts"] == 1
    assert len(fake.prompts) == 1


@pytest.mark.parametrize("reason", ["timeout: no answer", "network: ConnectError", "http_503: UNAVAILABLE",
                                    "bad_response: empty answer (MAX_TOKENS)"])
def test_transient_failures_are_retried_once(db_url, tmp_path, reason):
    fake = FakeGemini(fail_reason=reason)
    explanation = _explain(db_url, tmp_path, fake)
    assert explanation["source"] == "fallback" and explanation["attempts"] == 2
    assert len(fake.prompts) == 2


def test_no_retry_when_less_than_five_seconds_of_the_budget_are_left(db_url, tmp_path, monkeypatch):
    from backend.app.ai import runner
    now = [100.0]
    monkeypatch.setattr(runner, "_clock", lambda: now[0])

    class SlowFake(FakeGemini):
        def generate(self, system_instruction, prompt, timeout_seconds=None):
            now[0] += 16  # the first attempt used 16 of the 20 seconds
            return super().generate(system_instruction, prompt, timeout_seconds)

    fake = SlowFake(fail_reason="timeout: no answer")
    explanation = _explain(db_url, tmp_path, fake)
    assert explanation["attempts"] == 1 and explanation["latencyMs"] == 16000


def test_retry_gets_only_the_rest_of_the_20_second_budget(db_url, tmp_path, monkeypatch):
    from backend.app.ai import runner
    now = [0.0]
    monkeypatch.setattr(runner, "_clock", lambda: now[0])

    class SlowFake(FakeGemini):
        def generate(self, system_instruction, prompt, timeout_seconds=None):
            now[0] += 6
            return super().generate(system_instruction, prompt, timeout_seconds)

    fake = SlowFake(fail_reason="http_500: INTERNAL")
    _explain(db_url, tmp_path, fake)
    assert fake.timeouts == [20.0, 14.0]  # FR-21: never more than 20 s in total


def test_rejected_ai_text_is_never_stored(db_url, tmp_path):
    leak = "Why this may be suspicious:\nIP 203.0.113.77\nPossible risks:\nx\nInvestigation steps:\n1. a\n2. b"
    explanation = _explain(db_url, tmp_path, FakeGemini(answer=leak))
    assert explanation["source"] == "fallback"
    with connect(db_url) as connection:
        texts = [row[0] for row in connection.execute("SELECT content FROM ai_outputs").fetchall()]
        reason, = connection.execute("SELECT failure_reason FROM ai_outputs").fetchone()
    assert all("203.0.113.77" not in text for text in texts)
    assert reason == "validation: E3,E4"


def test_gemini_client_uses_the_shorter_timeout_for_a_retry():
    seen = []

    def handler(request):
        seen.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, json=answer("ok"))

    client = gemini_with(handler)
    client.generate("s", "p")
    client.generate("s", "p", timeout_seconds=7.5)
    assert seen == [20, 7.5]
