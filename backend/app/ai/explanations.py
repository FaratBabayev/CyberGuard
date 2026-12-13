"""AI explanation of one incident (FR-18), built only from the sanitized payload (FR-20)."""
import logging
from typing import Optional

from backend.app.ai import runner
from backend.app.ai.gemini_client import GeminiClient
from backend.app.ai.sanitizer import UnsafePayload, check_payload, incident_payload
from backend.app.errors import ApiError
from backend.app.repositories import ai_repo, incidents_repo
from backend.app.services.query_service import _database

logger = logging.getLogger("cyberguard.ai")

OUTPUT_TYPE = "incident_explanation"

SYSTEM_INSTRUCTION = """You are a security analyst assistant inside CyberGuard, a log analysis tool.
You receive a JSON description of ONE incident that a fixed detection rule found in a log file.
Use only the facts in that JSON. Do not invent host names, user names, attack tools or numbers.
IP addresses are partly masked on purpose (for example 198.51.x.x); do not guess the rest.
Write plain text with no Markdown symbols (no #, no *, no tables).
Use exactly these three headings, each on its own line:
Why this may be suspicious:
Possible risks:
Investigation steps:
Under "Investigation steps:" give at least two numbered steps (1., 2., ...).
Keep the whole answer under 220 words."""


def build_prompt(payload_json: str) -> str:
    return f"Incident data (JSON):\n{payload_json}"


def latest_explanation(database_url: str, incident_id: int) -> Optional[dict]:
    with _database(database_url) as connection:
        if incidents_repo.get_incident(connection, incident_id) is None:
            raise ApiError(404, "NOT_FOUND", f"Incident {incident_id} was not found.")
        row = ai_repo.latest_success(connection, output_type=OUTPUT_TYPE, incident_id=incident_id)
    return runner.output_json(row) if row else None


def explain_incident(database_url: str, client: GeminiClient, incident_id: int,
                     alerts=None) -> dict:
    # 1. Read what the payload needs, then close the connection before calling Gemini.
    with _database(database_url) as connection:
        incident = incidents_repo.get_incident(connection, incident_id)
        if incident is None:
            raise ApiError(404, "NOT_FOUND", f"Incident {incident_id} was not found.")
        usernames = ai_repo.analysis_usernames(connection, incident["analysis_id"])
        counts = ai_repo.evidence_counts(connection, incident_id)

    # 2. Build and check the sanitized payload. If anything private is left, send nothing.
    text, reason, latency_ms, attempts = None, None, 0, 0
    try:
        payload_json = check_payload(incident_payload(incident, counts, usernames), usernames)
    except UnsafePayload as error:
        reason = f"unsafe_payload: {error}"
    else:
        text, reason, latency_ms = runner.ask_gemini(client, SYSTEM_INSTRUCTION, build_prompt(payload_json))
        attempts = 1

    # 3. Store the result (or the failure) and answer.
    with _database(database_url) as connection:
        saved = runner.record_outcome(connection, client, output_type=OUTPUT_TYPE, text=text,
                                      reason=reason, incident_id=incident_id,
                                      analysis_id=incident["analysis_id"], alerts=alerts,
                                      latency_ms=latency_ms, attempts=attempts)
    if saved is None:
        raise runner.unavailable_error(reason)
    return saved
