"""Test helpers for the AI tests: a fake Gemini client and an app with it installed."""
from pathlib import Path
from typing import List, Optional

from fastapi.testclient import TestClient

from backend.app.ai.gemini_client import AIUnavailable
from backend.app.config import Settings
from backend.app.main import create_app
from backend.tests.auth_helpers import sign_in

SAMPLES = Path(__file__).resolve().parents[2] / "samples"

CANNED_EXPLANATION = """Why this may be suspicious:
Many failed logins came from one masked IP in a short time.
Possible risks:
Someone may be guessing passwords.
Investigation steps:
1. Check whether the source IP is known.
2. Review the affected accounts and enable lockout."""


class FakeGemini:
    """Stands in for GeminiClient. Records every prompt so tests can inspect what would be sent.

    answers: optional list of answers for successive calls; an AIUnavailable instance in the list
    is raised instead of answered. When the list is used up, `answer` / `fail_reason` apply.
    """

    model = "fake-model"
    configured = True
    timeout_seconds = 20

    def __init__(self, answer: str = CANNED_EXPLANATION, fail_reason: Optional[str] = None,
                 answers: Optional[list] = None):
        self.answer = answer
        self.fail_reason = fail_reason
        self.answers = list(answers or [])
        self.prompts: List[str] = []
        self.system_instructions: List[str] = []
        self.timeouts: List[float] = []

    def generate(self, system_instruction: str, prompt: str, timeout_seconds=None) -> str:
        self.system_instructions.append(system_instruction)
        self.prompts.append(prompt)
        self.timeouts.append(timeout_seconds)
        if self.answers:
            item = self.answers.pop(0)
            if isinstance(item, AIUnavailable):
                raise item
            return item
        if self.fail_reason:
            raise AIUnavailable(self.fail_reason)
        return self.answer


def make_client(database_url: str, tmp_path: Path, ai_client) -> TestClient:
    settings = Settings(database_url=database_url, log_dir=tmp_path / "logs",
                        upload_dir=tmp_path / "uploads")
    app = create_app(settings)
    app.state.ai_client = ai_client
    return sign_in(TestClient(app), "analyst")


def upload(client: TestClient, name: str) -> dict:
    path = SAMPLES / name
    response = client.post("/api/v1/analyses", files={"file": (path.name, path.read_bytes(), "text/plain")})
    assert response.status_code == 201, response.text
    return response.json()["data"]


def incident_ids(client: TestClient, analysis_id: int) -> List[int]:
    response = client.get("/api/v1/incidents", params={"analysisId": analysis_id, "limit": 100})
    return [item["id"] for item in response.json()["data"]]
