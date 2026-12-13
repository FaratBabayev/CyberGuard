"""Shared steps of both AI features: call Gemini, check the answer, retry once, fall back, store.

Flow (AI_DESIGN.md):
  1. attempt 1 -> clean -> validate
  2. on a validation failure, timeout, network error, empty answer or HTTP 5xx: retry ONCE, but only
     if at least 5 seconds of the 20-second budget are left (FR-21 keeps its 20 s limit)
     no retry for: not configured, HTTP 4xx (including 429 quota and 404 unknown model), blocked
  3. still no valid answer -> a rule-based text (ai/fallback.py), stored with status 'fallback' and
     shown with the label "Fallback (AI unavailable)"; the answer is HTTP 200.
The failure is logged (FR-23) and counted for the AI alerts (FR-27, fallback-rate metric). The
analysis and incidents never depend on AI.
"""
import logging
import re
import time
from dataclasses import dataclass
from typing import Callable, List, Optional

from backend.app.ai.gemini_client import AIUnavailable, GeminiClient
from backend.app.ai.validation import clean
from backend.app.repositories import ai_repo

logger = logging.getLogger("cyberguard.ai")

MAX_ATTEMPTS = 2
RETRY_MIN_SECONDS_LEFT = 5
FALLBACK_LABEL = "Fallback (AI unavailable)"
_clock = time.perf_counter  # replaced in tests


@dataclass
class Outcome:
    text: Optional[str]          # validated Gemini text, or None
    reason: Optional[str]        # short failure code when text is None
    attempts: int                # Gemini calls made (0, 1 or 2)
    latency_ms: int              # total time the user waited for Gemini


def is_retryable(reason: Optional[str]) -> bool:
    if not reason:
        return False
    if reason.startswith(("timeout", "network", "bad_response", "validation")):
        return True
    match = re.match(r"http_(\d+)", reason)
    return bool(match) and int(match.group(1)) >= 500


def generate_validated(client: GeminiClient, system_instruction: str, prompt: str,
                       validate: Callable[[str], List[str]],
                       prepare: Callable[[str], str] = clean) -> Outcome:
    """Ask Gemini, check the answer, retry once when it makes sense. Never raises AIUnavailable."""
    if not getattr(client, "configured", True):  # no key or model: no call at all
        return Outcome(None, "not_configured: GEMINI_API_KEY or GEMINI_MODEL is not set", 0, 0)
    budget = float(client.timeout_seconds)
    started = _clock()
    reason, attempts = None, 0
    while attempts < MAX_ATTEMPTS:
        remaining = budget - (_clock() - started)
        if attempts > 0 and (not is_retryable(reason) or remaining < RETRY_MIN_SECONDS_LEFT):
            break
        attempts += 1
        try:
            answer = prepare(client.generate(system_instruction, prompt, timeout_seconds=remaining))
        except AIUnavailable as error:
            reason = error.reason
            continue
        problems = validate(answer)
        if not problems:
            return Outcome(answer, None, attempts, _elapsed_ms(started))
        reason = "validation: " + ",".join(problems)
        logger.info("AI answer broke output rules %s (attempt %d)", ",".join(problems), attempts)
    return Outcome(None, reason, attempts, _elapsed_ms(started))


def _elapsed_ms(started: float) -> int:
    return max(0, int((_clock() - started) * 1000))


def reason_text(reason: Optional[str]) -> Optional[str]:
    """The failure reason in plain words for the dashboard."""
    if not reason:
        return None
    match = re.match(r"http_(\d+)", reason)
    if reason.startswith("not_configured"):
        return "AI is not configured on this server (GEMINI_API_KEY or GEMINI_MODEL is missing)."
    if reason.startswith("timeout"):
        return "Gemini did not answer in time."
    if reason.startswith("network"):
        return "Gemini could not be reached."
    if reason.startswith("validation"):
        return "Gemini's answer did not follow the required format or privacy rules."
    if reason.startswith("unsafe_payload"):
        return "The incident data could not be sanitized safely, so nothing was sent to Gemini."
    if reason.startswith("blocked"):
        return "Gemini refused to answer this request."
    if match and match.group(1) == "429":
        return "The Gemini quota is used up for now."
    if match and match.group(1) == "404":
        return "The configured Gemini model was not found (check GEMINI_MODEL)."
    if match and int(match.group(1)) >= 500:
        return "Gemini had a server error."
    if match:
        return f"Gemini rejected the request (HTTP {match.group(1)})."
    return "Gemini gave an empty or unreadable answer."


def output_json(row: dict) -> dict:
    fallback = row["status"] == "fallback"
    model = row["model_name"]
    return {
        "type": row["output_type"],
        "text": row["content"],
        "model": model,
        "source": "fallback" if fallback else "ai",
        "label": FALLBACK_LABEL if fallback else f"AI (Gemini, {model or 'unknown model'})",
        "reason": reason_text(row.get("failure_reason")) if fallback else None,
        "latencyMs": row.get("latency_ms"),
        "attempts": row.get("attempts"),
        "createdAt": row["created_at"].isoformat() if row["created_at"] else None,
    }


def record_outcome(connection, client: GeminiClient, *, output_type: str, outcome: Outcome,
                   fallback_text: str, analysis_id: Optional[int] = None,
                   incident_id: Optional[int] = None, alerts=None) -> dict:
    """Store the Gemini text or the fallback text, with duration and reason. Returns the output."""
    target = f"incident {incident_id}" if incident_id is not None else f"analysis {analysis_id}"
    if alerts is not None:  # FR-27: 3 AI failures in a row send a Telegram alert
        alerts.record_ai_result(outcome.text is not None, outcome.reason)
    if outcome.text is not None:
        row = ai_repo.insert_output(connection, output_type=output_type, status="success",
                                    analysis_id=analysis_id, incident_id=incident_id,
                                    content=outcome.text, model_name=client.model,
                                    latency_ms=outcome.latency_ms, attempts=outcome.attempts)
        logger.info("AI %s created for %s (%d ms, %d attempt(s))", output_type, target,
                    outcome.latency_ms, outcome.attempts)
    else:
        row = ai_repo.insert_output(connection, output_type=output_type, status="fallback",
                                    analysis_id=analysis_id, incident_id=incident_id,
                                    content=fallback_text, model_name=client.model,
                                    latency_ms=outcome.latency_ms, attempts=outcome.attempts,
                                    failure_reason=outcome.reason)
        logger.warning("AI request failed for %s (%s); rule-based fallback shown", target, outcome.reason)
    return output_json(row)
