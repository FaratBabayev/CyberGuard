"""Shared steps of both AI features: call Gemini, store the result, turn failures into 503.

The analysis and incidents never depend on AI. When AI fails, the failure is logged
(FR-23), stored in ai_outputs with status 'unavailable', and the user gets a clear
"AI is unavailable" message while everything else keeps working (FR-21).
"""
import logging
import time
from typing import Optional

from backend.app.ai.gemini_client import AIUnavailable, GeminiClient
from backend.app.errors import ApiError
from backend.app.repositories import ai_repo

logger = logging.getLogger("cyberguard.ai")


def ask_gemini(client: GeminiClient, system_instruction: str, prompt: str) -> tuple:
    """Return (text, None, latency_ms) on success or (None, reason, latency_ms) on failure.
    Never raises AIUnavailable."""
    started = time.perf_counter()
    try:
        text, reason = client.generate(system_instruction, prompt), None
    except AIUnavailable as error:
        text, reason = None, error.reason
    return text, reason, int((time.perf_counter() - started) * 1000)


def output_json(row: dict) -> dict:
    return {
        "type": row["output_type"],
        "text": row["content"],
        "model": row["model_name"],
        "createdAt": row["created_at"].isoformat() if row["created_at"] else None,
    }


def record_outcome(connection, client: GeminiClient, *, output_type: str, text: Optional[str],
                   reason: Optional[str], analysis_id: Optional[int] = None,
                   incident_id: Optional[int] = None, alerts=None,
                   latency_ms: Optional[int] = None, attempts: int = 1) -> Optional[dict]:
    """Save the result. Returns the saved output on success, None on failure (already logged).

    It does not raise: the caller raises unavailable_error() after the database block, so the
    'unavailable' row is committed and not rolled back with the error.
    """
    target = f"incident {incident_id}" if incident_id is not None else f"analysis {analysis_id}"
    if alerts is not None:  # FR-27: 3 AI failures in a row send a Telegram alert
        alerts.record_ai_result(text is not None, reason)
    if text is not None:
        row = ai_repo.insert_output(connection, output_type=output_type, status="success",
                                    analysis_id=analysis_id, incident_id=incident_id,
                                    content=text, model_name=client.model,
                                    latency_ms=latency_ms, attempts=attempts)
        logger.info("AI %s created for %s", output_type, target)
        return output_json(row)

    ai_repo.insert_output(connection, output_type=output_type, status="unavailable",
                          analysis_id=analysis_id, incident_id=incident_id, model_name=client.model,
                          latency_ms=latency_ms, attempts=attempts, failure_reason=reason)
    logger.warning("AI request failed for %s (%s)", target, reason)
    return None


def unavailable_error(reason: Optional[str]) -> ApiError:
    """503 AI_UNAVAILABLE with a message the dashboard shows next to the incident (FR-21)."""
    if reason and reason.startswith("not_configured"):
        message = ("AI is not configured on this server (GEMINI_API_KEY or GEMINI_MODEL is missing). "
                   "The incidents and evidence are still available.")
    else:
        message = ("AI is unavailable right now. The detected incidents and evidence are still "
                   "available; try again later.")
    return ApiError(503, "AI_UNAVAILABLE", message, [{"field": "ai", "message": reason or "unknown"}])
