"""AI summary of one log analysis (FR-19): about 150 words at most, from sanitized data only (FR-20)."""
import logging
from typing import Optional

from backend.app.ai import runner
from backend.app.ai.gemini_client import GeminiClient
from backend.app.ai.sanitizer import UnsafePayload, analysis_payload, check_payload, incident_payload
from backend.app.errors import ApiError
from backend.app.repositories import ai_repo, analyses_repo, incidents_repo
from backend.app.services.query_service import _database
from backend.app.services.severity import SEVERITY_LEVELS

logger = logging.getLogger("cyberguard.ai")

OUTPUT_TYPE = "analysis_summary"
WORD_LIMIT = 150
MAX_INCIDENTS_READ = 50  # the payload keeps the 10 most severe; reading 50 is plenty to choose from

SYSTEM_INSTRUCTION = f"""You are a security analyst assistant inside CyberGuard, a log analysis tool.
You receive a JSON summary of ONE analyzed log file: line and event counts, incident counts by
severity and the most severe incidents found by fixed detection rules.
Write a summary of at most {WORD_LIMIT} words in plain text (no Markdown symbols, no lists of more
than three items). State the number of incidents for each severity level, then the most important
findings, most severe first. If there are no incidents, say so plainly.
Use only the facts in the JSON. IP addresses are partly masked on purpose; do not guess the rest."""


def build_prompt(payload_json: str) -> str:
    return f"Analysis data (JSON):\n{payload_json}"


def limit_words(text: str, limit: int = WORD_LIMIT) -> str:
    """Keep the summary near the limit even if the model writes too much (FR-19)."""
    words = text.split()
    if len(words) <= limit + 20:  # "about 150 words": allow a small margin
        return text
    return " ".join(words[:limit]).rstrip(",;:") + " …"


def latest_summary(database_url: str, analysis_id: int) -> Optional[dict]:
    with _database(database_url) as connection:
        if analyses_repo.get_analysis(connection, analysis_id) is None:
            raise ApiError(404, "NOT_FOUND", f"Analysis {analysis_id} was not found.")
        row = ai_repo.latest_success(connection, output_type=OUTPUT_TYPE, analysis_id=analysis_id)
    return runner.output_json(row) if row else None


def summarize_analysis(database_url: str, client: GeminiClient, analysis_id: int,
                       alerts=None) -> dict:
    # 1. Read everything the payload needs, then close the connection before calling Gemini.
    with _database(database_url) as connection:
        analysis = analyses_repo.get_analysis(connection, analysis_id)
        if analysis is None:
            raise ApiError(404, "NOT_FOUND", f"Analysis {analysis_id} was not found.")
        usernames = ai_repo.analysis_usernames(connection, analysis_id)
        by_severity = analyses_repo.incident_counts_by_severity(connection, [analysis_id]).get(analysis_id, {})
        suspicious = analyses_repo.suspicious_counts(connection, [analysis_id]).get(analysis_id, 0)
        rows, _ = incidents_repo.list_incidents(connection, severity=None, status=None,
                                                analysis_id=analysis_id, limit=MAX_INCIDENTS_READ, offset=0)
        incidents = [incident_payload(row, ai_repo.evidence_counts(connection, row["id"]), usernames)
                     for row in rows]

    counts = {severity: int(by_severity.get(severity, 0)) for severity in SEVERITY_LEVELS}

    # 2. Build and check the sanitized payload. If anything private is left, send nothing.
    text, reason, latency_ms, attempts = None, None, 0, 0
    try:
        payload_json = check_payload(analysis_payload(analysis, counts, suspicious, incidents), usernames)
    except UnsafePayload as error:
        reason = f"unsafe_payload: {error}"
    else:
        text, reason, latency_ms = runner.ask_gemini(client, SYSTEM_INSTRUCTION, build_prompt(payload_json))
        attempts = 1
        if text is not None:
            text = limit_words(text)

    # 3. Store the result (or the failure) and answer.
    with _database(database_url) as connection:
        saved = runner.record_outcome(connection, client, output_type=OUTPUT_TYPE, text=text,
                                      reason=reason, analysis_id=analysis_id, alerts=alerts,
                                      latency_ms=latency_ms, attempts=attempts)
    if saved is None:
        raise runner.unavailable_error(reason)
    return saved
