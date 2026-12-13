"""AI summary of one log analysis (FR-19): at most 150 words, starting with the incident counts
line, from sanitized data only (FR-20)."""
import logging
from typing import Optional

from backend.app.ai import fallback, runner
from backend.app.ai.validation import SUMMARY_MAX_WORDS, clean, cut_summary, summary_problems
from backend.app.ai.gemini_client import GeminiClient
from backend.app.ai.sanitizer import UnsafePayload, analysis_payload, check_payload, incident_payload
from backend.app.errors import ApiError
from backend.app.repositories import ai_repo, analyses_repo, incidents_repo
from backend.app.services.query_service import _database
from backend.app.services.severity import SEVERITY_LEVELS

logger = logging.getLogger("cyberguard.ai")

OUTPUT_TYPE = "analysis_summary"
WORD_LIMIT = SUMMARY_MAX_WORDS
MAX_INCIDENTS_READ = 50  # the payload keeps the 10 most severe; reading 50 is plenty to choose from

SYSTEM_INSTRUCTION = f"""You are a security analyst assistant inside CyberGuard, a log analysis tool.
You receive a JSON summary of ONE analyzed log file: line and event counts, incident counts by
severity and the most severe incidents found by fixed detection rules.
Write a summary of at most {WORD_LIMIT} words in plain text (no Markdown symbols such as #, *, | or
backticks, no lists of more than three items).
The FIRST line must be exactly in this form, with the numbers from incidentCountsBySeverity:
Incidents: Critical N, High N, Medium N, Low N.
After that line, describe the most important findings, most severe first. If there are no incidents,
say so plainly. Use only the facts in the JSON. IP addresses are partly masked on purpose; do not
guess the rest. Never write user names."""


def build_prompt(payload_json: str) -> str:
    return f"Analysis data (JSON):\n{payload_json}"


def latest_summary(database_url: str, analysis_id: int) -> Optional[dict]:
    with _database(database_url) as connection:
        if analyses_repo.get_analysis(connection, analysis_id) is None:
            raise ApiError(404, "NOT_FOUND", f"Analysis {analysis_id} was not found.")
        row = ai_repo.latest_shown(connection, output_type=OUTPUT_TYPE, analysis_id=analysis_id)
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
    try:
        payload_json = check_payload(analysis_payload(analysis, counts, suspicious, incidents), usernames)
    except UnsafePayload as error:
        outcome = runner.Outcome(None, f"unsafe_payload: {error}", 0, 0)
    else:
        # 3. Ask Gemini; the answer is cut to 150 words (counts line kept) and must pass S1-S5.
        outcome = summarize_payload(client, payload_json, counts, usernames)

    # 4. Store the Gemini text or the rule-based fallback, and answer (always 200, FR-21).
    with _database(database_url) as connection:
        return runner.record_outcome(connection, client, output_type=OUTPUT_TYPE, outcome=outcome,
                                     fallback_text=fallback.summary(counts, incidents, usernames),
                                     analysis_id=analysis_id, alerts=alerts)


def summarize_payload(client: GeminiClient, payload_json: str, counts: dict, usernames) -> runner.Outcome:
    """The Gemini step alone (also used by scripts/evaluate_ai.py)."""
    usernames = list(usernames)
    return runner.generate_validated(
        client, SYSTEM_INSTRUCTION, build_prompt(payload_json),
        validate=lambda text: summary_problems(text, counts, usernames),
        prepare=lambda text: cut_summary(clean(text)))
