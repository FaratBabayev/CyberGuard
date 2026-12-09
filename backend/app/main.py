"""FastAPI application factory.

Start the server from the project root with:
    python -m uvicorn backend.app.main:create_app --factory --reload
A factory is used so that importing this module does not read .env or open logs.
"""
import logging
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from backend.app.ai.gemini_client import GeminiClient
from backend.app.alerts.rules import AlertService
from backend.app.alerts.telegram import TelegramSender
from backend.app.config import Settings, load_settings
from backend.app.errors import register_error_handlers
from backend.app.logging_config import configure_logging
from backend.app.routes import analyses, health, incidents, stats

logger = logging.getLogger("cyberguard.app")

# The dashboard (plain HTML, CSS and JavaScript) lives in <project root>/frontend.
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    """Build the FastAPI app. Pass settings in tests; leave None to read the environment."""
    if settings is None:
        settings = load_settings()

    configure_logging(settings.log_dir, settings.log_level)

    app = FastAPI(
        title="CyberGuard API",
        description="AI-powered security log analyzer. The dashboard is served at /.",
        version="0.2.0",
    )
    app.state.settings = settings
    # Gemini client (Phase 9). Without GEMINI_API_KEY it reports "AI unavailable" and makes no call.
    app.state.ai_client = GeminiClient(settings.gemini_api_key, settings.gemini_model,
                                       settings.ai_timeout_seconds)
    # Telegram alerts (Phase 10). Without a token and chat ID, alerts are only logged.
    app.state.alerts = AlertService(
        TelegramSender(settings.telegram_bot_token, settings.telegram_chat_id),
        database_url=settings.database_url,
    )
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(analyses.router)
    app.include_router(incidents.router)
    app.include_router(stats.router)

    @app.middleware("http")
    async def add_security_headers(request, call_next):
        """Basic browser hardening for every response (Phase 11 security review)."""
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")  # no MIME guessing
        response.headers.setdefault("X-Frame-Options", "DENY")            # no clickjacking in frames
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    # Serve the dashboard from the same server (D-12): one origin, so no CORS is needed.
    # Mounted last, so /api/v1/..., /health and /docs keep priority. An unknown URL still
    # gets the JSON 404 error envelope.
    if FRONTEND_DIR.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")

    logger.info("CyberGuard backend started (AI %s, Telegram alerts %s)",
                "configured" if app.state.ai_client.configured else "not configured",
                "configured" if app.state.alerts.sender.configured else "not configured")
    return app
