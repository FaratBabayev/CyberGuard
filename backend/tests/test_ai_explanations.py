"""AI explanation (FR-18) and summary (FR-19) endpoints with a fake Gemini client."""
from pathlib import Path

import pytest

from backend.app.ai.summaries import WORD_LIMIT, limit_words
from backend.app.db import connect
from database.init_db import apply_schema

from backend.tests.ai_fakes import CANNED_EXPLANATION, FakeGemini, incident_ids, make_client, upload


@pytest.fixture
def db_url(empty_test_schema: str) -> str:
    apply_schema(empty_test_schema)
    return empty_test_schema


def test_explanation_is_created_saved_and_returned(db_url: str, tmp_path: Path):
    fake = FakeGemini()
    client = make_client(db_url, tmp_path, fake)
    incident_id = incident_ids(client, upload(client, "auth_sample.log")["analysisId"])[0]

    before = client.get(f"/api/v1/incidents/{incident_id}/explanation")
    assert before.status_code == 200 and before.json()["data"]["explanation"] is None

    created = client.post(f"/api/v1/incidents/{incident_id}/explanation")
    assert created.status_code == 200
    explanation = created.json()["data"]["explanation"]
    assert explanation["text"] == CANNED_EXPLANATION
    assert explanation["model"] == "fake-model"
    assert explanation["type"] == "incident_explanation"

    saved = client.get(f"/api/v1/incidents/{incident_id}/explanation").json()["data"]["explanation"]
    assert saved == explanation

    with connect(db_url) as connection:
        status, = connection.execute("SELECT status FROM ai_outputs WHERE incident_id = %s",
                                     (incident_id,)).fetchone()
    assert status == "success"


def test_explanation_prompt_asks_for_reasons_risks_and_two_steps(db_url: str, tmp_path: Path):
    fake = FakeGemini()
    client = make_client(db_url, tmp_path, fake)
    incident_id = incident_ids(client, upload(client, "web_access_sample.log")["analysisId"])[0]
    client.post(f"/api/v1/incidents/{incident_id}/explanation")

    instruction = fake.system_instructions[0]
    for required in ("Why this may be suspicious:", "Possible risks:", "Investigation steps:",
                     "at least two numbered steps", "Use only the facts"):
        assert required in instruction
    assert '"detectionRule": "FR-06c' in fake.prompts[0]
    assert '"endpoint": "/api/orders"' in fake.prompts[0]


def test_summary_is_created_and_limited_to_about_150_words(db_url: str, tmp_path: Path):
    long_answer = " ".join(["word"] * 400)
    fake = FakeGemini(answer=long_answer)
    client = make_client(db_url, tmp_path, fake)
    analysis_id = upload(client, "auth_sample.log")["analysisId"]

    assert client.get(f"/api/v1/analyses/{analysis_id}/summary").json()["data"]["summary"] is None
    response = client.post(f"/api/v1/analyses/{analysis_id}/summary")
    assert response.status_code == 200
    summary = response.json()["data"]["summary"]
    assert summary["type"] == "analysis_summary"
    assert len(summary["text"].split()) <= WORD_LIMIT + 1  # +1 for the "…"

    prompt = fake.prompts[0]
    assert '"incidentCountsBySeverity": {"Critical": 2, "High": 0, "Low": 1, "Medium": 0}' in prompt
    assert '"totalIncidents": 3' in prompt
    assert f"at most {WORD_LIMIT} words" in fake.system_instructions[0]


def test_summary_of_a_file_without_incidents_still_works(db_url: str, tmp_path: Path):
    fake = FakeGemini(answer="No incidents were found.")
    client = make_client(db_url, tmp_path, fake)
    analysis_id = upload(client, "mixed_with_invalid_lines.log")["analysisId"]
    response = client.post(f"/api/v1/analyses/{analysis_id}/summary")
    assert response.status_code == 200
    assert '"totalIncidents": 0' in fake.prompts[0]


@pytest.mark.parametrize("method, path", [
    ("get", "/api/v1/incidents/999999/explanation"),
    ("post", "/api/v1/incidents/999999/explanation"),
    ("get", "/api/v1/analyses/999999/summary"),
    ("post", "/api/v1/analyses/999999/summary"),
])
def test_unknown_ids_return_404_without_calling_ai(db_url: str, tmp_path: Path, method: str, path: str):
    fake = FakeGemini()
    client = make_client(db_url, tmp_path, fake)
    response = getattr(client, method)(path)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
    assert fake.prompts == []


def test_limit_words_keeps_short_text_unchanged():
    assert limit_words("Two incidents were found.") == "Two incidents were found."
    assert limit_words(" ".join(["x"] * 160)) == " ".join(["x"] * 160)  # within the small margin
