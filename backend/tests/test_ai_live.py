"""Optional live test against the real Gemini API.

Skipped in the normal test run. To run it once (it uses your free-tier quota):
    PowerShell:  $env:CYBERGUARD_LIVE_AI="1"; python -m pytest backend/tests/test_ai_live.py -v
It needs GEMINI_API_KEY and GEMINI_MODEL in .env. Only a synthetic, sanitized payload is sent.
"""
import json
import os

import pytest

from backend.app.ai import explanations
from backend.app.ai.gemini_client import GeminiClient
from backend.app.config import load_settings

pytestmark = pytest.mark.skipif(os.environ.get("CYBERGUARD_LIVE_AI") != "1",
                                reason="live Gemini test: set CYBERGUARD_LIVE_AI=1 to run it")

SYNTHETIC_PAYLOAD = {
    "incidentType": "FAILED_LOGIN_BURST",
    "detectionRule": "FR-06a: 5 or more failed logins from the same source IP within 2 minutes",
    "severity": "Critical",
    "peakCountInOneWindow": 52,
    "durationSeconds": 102,
    "sourceIpMasked": "203.0.x.x",
    "outcomeCounts": {"failure": 52},
}


def test_gemini_explains_a_synthetic_incident():
    settings = load_settings()
    if not settings.gemini_api_key or not settings.gemini_model:
        pytest.skip("GEMINI_API_KEY and GEMINI_MODEL must be set in .env")
    client = GeminiClient(settings.gemini_api_key, settings.gemini_model, settings.ai_timeout_seconds)

    text = client.generate(explanations.SYSTEM_INSTRUCTION,
                           explanations.build_prompt(json.dumps(SYNTHETIC_PAYLOAD)))

    print(f"\nModel {settings.gemini_model} answered:\n{text}")
    assert "Investigation steps" in text
    assert "1." in text and "2." in text
