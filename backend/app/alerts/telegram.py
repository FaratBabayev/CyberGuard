"""Send a message to the team's Telegram chat (one function: send_alert).

Used by the backend and by the separate health checker, so this file must not import the
backend settings. The bot token is part of the Telegram API URL, so:
- the URL is never logged (only the error type is),
- httpx's own request logging is turned down to WARNING, because at INFO level it would
  write the full URL, token included, to any log the app configures (FR-29).

API reference: https://core.telegram.org/bots/api#sendmessage
"""
import logging
from typing import Optional

import httpx

TELEGRAM_URL = "https://api.telegram.org/bot{token}/sendMessage"
MAX_MESSAGE_LENGTH = 4096  # Telegram's limit for one message
DEFAULT_TIMEOUT_SECONDS = 10

logger = logging.getLogger("cyberguard.alerts")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


class TelegramSender:
    def __init__(self, token: Optional[str], chat_id: Optional[str],
                 timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
                 transport: Optional[httpx.BaseTransport] = None):
        self._token = token
        self.chat_id = chat_id
        self.timeout_seconds = timeout_seconds
        self._transport = transport  # tests pass a fake transport; normally None

    def __repr__(self) -> str:  # never show the token
        return f"TelegramSender(configured={self.configured})"

    @property
    def configured(self) -> bool:
        return bool(self._token and self.chat_id)

    def send_alert(self, text: str) -> bool:
        """Send one message. Returns True if Telegram accepted it. Never raises."""
        if not self.configured:
            logger.warning("Telegram is not configured (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID); "
                           "alert not sent: %s", text.splitlines()[0][:120])
            return False

        body = {"chat_id": self.chat_id, "text": text[:MAX_MESSAGE_LENGTH],
                "disable_web_page_preview": True}
        try:
            with httpx.Client(timeout=self.timeout_seconds, transport=self._transport) as client:
                response = client.post(TELEGRAM_URL.format(token=self._token), json=body)
        except httpx.HTTPError as error:
            logger.warning("Telegram alert failed (%s)", type(error).__name__)
            return False

        if response.status_code != 200:
            logger.warning("Telegram alert failed (HTTP %s)", response.status_code)
            return False
        try:
            accepted = response.json().get("ok") is True
        except ValueError:
            accepted = False
        if not accepted:
            logger.warning("Telegram alert failed (answer was not ok)")
        return accepted
