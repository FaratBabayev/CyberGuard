"""AI explanation (FR-18) and summary (FR-19) endpoints with a fake Gemini client."""
from pathlib import Path

import pytest

from backend.app.ai.summaries import WORD_LIMIT
from backend.app.ai.validation import counts_line, cut_summary, summary_problems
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


AUTH_COUNTS = {"Critical": 2, "High": 0, "Medium": 0, "Low": 1}


def test_summary_is_cut_to_150_words_and_keeps_the_counts_line(db_url: str, tmp_path: Path):
    long_answer = counts_line(AUTH_COUNTS) + "\n" + " ".join(["word"] * 400)
    fake = FakeGemini(answer=long_answer)
    client = make_client(db_url, tmp_path, fake)
    analysis_id = upload(client, "auth_sample.log")["analysisId"]

    assert client.get(f"/api/v1/analyses/{analysis_id}/summary").json()["data"]["summary"] is None
    response = client.post(f"/api/v1/analyses/{analysis_id}/summary")
    assert response.status_code == 200
    summary = response.json()["data"]["summary"]
    assert summary["type"] == "analysis_summary"
    assert len(summary["text"].split()) <= WORD_LIMIT
    assert summary["text"].splitlines()[0] == "Incidents: Critical 2, High 0, Medium 0, Low 1."

    prompt = fake.prompts[0]
    assert '"incidentCountsBySeverity": {"Critical": 2, "High": 0, "Low": 1, "Medium": 0}' in prompt
    assert '"totalIncidents": 3' in prompt
    assert f"at most {WORD_LIMIT} words" in fake.system_instructions[0]
    assert "Incidents: Critical N, High N, Medium N, Low N." in fake.system_instructions[0]


def test_summary_of_a_file_without_incidents_still_works(db_url: str, tmp_path: Path):
    fake = FakeGemini(answer="Incidents: Critical 0, High 0, Medium 0, Low 0.\nNo incidents were found.")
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


def test_cut_summary_keeps_short_text_unchanged():
    text = counts_line(AUTH_COUNTS) + "\nTwo Critical incidents were found."
    assert cut_summary(text) == text


def test_cut_summary_never_cuts_the_counts_line():
    head = counts_line(AUTH_COUNTS)
    cut = cut_summary(head + "\n" + " ".join(["x"] * 300))
    assert cut.splitlines()[0] == head
    assert len(cut.split()) == WORD_LIMIT and cut.endswith("…")
    assert summary_problems(cut, AUTH_COUNTS) == []


@pytest.mark.parametrize("text, code", [
    ("Two incidents.", "S1"),                                                   # no counts line
    ("Incidents: Critical 3, High 0, Medium 0, Low 1.\nx", "S1"),              # wrong number
    ("Incidents: Critical 2, High 0, Medium 0, Low 1.\n" + "w " * 150, "S2"),  # 151+ words
    ("Incidents: Critical 2, High 0, Medium 0, Low 1.\nFrom 203.0.113.77.", "S3"),
    ("Incidents: Critical 2, High 0, Medium 0, Low 1.\nUser alice failed.", "S4"),
    ("Incidents: Critical 2, High 0, Medium 0, Low 1.\n# Findings", "S5"),
])
def test_summary_rules(text, code):
    assert code in summary_problems(text, AUTH_COUNTS, ["alice"])
    good = "Incidents: Critical 2, High 0, Medium 0, Low 1.\nTwo Critical login bursts from 203.0.x.x."
    assert summary_problems(good, AUTH_COUNTS, ["alice"]) == []
