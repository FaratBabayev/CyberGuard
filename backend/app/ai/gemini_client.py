"""Small client for the Gemini REST API (generateContent).

Only this file talks to Google. It never logs the API key, the prompt or the payload.
Every problem (no key, timeout, HTTP error, blocked or empty answer) becomes
AIUnavailable with a short reason, so the caller can show "AI is unavailable" (FR-21).

API reference: https://ai.google.dev/api/generate-content
"""
from typing import Optional

import httpx

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class AIUnavailable(Exception):
    """The AI answer could not be produced. `reason` is short and safe to log and store."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class GeminiClient:
    def __init__(self, api_key: Optional[str], model: Optional[str], timeout_seconds: float = 20,
                 transport: Optional[httpx.BaseTransport] = None):
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self._transport = transport  # tests pass a fake transport; normally None

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.model)

    def generate(self, system_instruction: str, prompt: str,
                 timeout_seconds: Optional[float] = None) -> str:
        """Return Gemini's text answer, or raise AIUnavailable.
        timeout_seconds: what is left of the request budget (a retry gets less than the full 20 s)."""
        timeout = self.timeout_seconds if timeout_seconds is None else max(0.1, timeout_seconds)
        if not self.api_key:
            raise AIUnavailable("not_configured: GEMINI_API_KEY is not set")
        if not self.model:
            raise AIUnavailable("not_configured: GEMINI_MODEL is not set")

        body = {
            "system_instruction": {"parts": [{"text": system_instruction}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2},
        }
        headers = {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}

        try:
            with httpx.Client(timeout=timeout, transport=self._transport) as client:
                response = client.post(GEMINI_URL.format(model=self.model), json=body, headers=headers)
        except httpx.TimeoutException:
            raise AIUnavailable(f"timeout: no answer within {timeout:g} seconds") from None
        except httpx.HTTPError as error:
            raise AIUnavailable(f"network: {type(error).__name__}") from None

        if response.status_code != 200:
            raise AIUnavailable(f"http_{response.status_code}: {_error_status(response)}")

        try:
            data = response.json()
        except ValueError:
            raise AIUnavailable("bad_response: the answer was not JSON") from None
        return _extract_text(data)


def _error_status(response: httpx.Response) -> str:
    """Google's short error status (e.g. RESOURCE_EXHAUSTED), without the full message."""
    try:
        return str(response.json()["error"]["status"])
    except (ValueError, KeyError, TypeError):
        return "error"


def _extract_text(data: dict) -> str:
    feedback = data.get("promptFeedback") or {}
    if feedback.get("blockReason"):
        raise AIUnavailable(f"blocked: {feedback['blockReason']}")

    candidates = data.get("candidates") or []
    if not candidates:
        raise AIUnavailable("bad_response: no candidates in the answer")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    # Skip "thought" parts that thinking models may return; keep only the answer text.
    text = "".join(part.get("text", "") for part in parts if not part.get("thought")).strip()
    if not text:
        reason = candidates[0].get("finishReason", "EMPTY")
        raise AIUnavailable(f"bad_response: empty answer ({reason})")
    return text
