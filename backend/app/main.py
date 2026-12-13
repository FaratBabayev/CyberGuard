"""FastAPI application factory.

Start the server from the project root with:
    python -m uvicorn backend.app.main:create_app --factory --reload
A factory is used so that importing this module does not read .env or open logs.
"""
import logging
import time
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from backend.app.ai.gemini_client import GeminiClient
from backend.app.alerts.rules import AlertService
from backend.app.alerts.telegram import TelegramSender
from backend.app.auth.limits import LoginLimiter
from backend.app.config import Settings, load_settings
from backend.app.errors import error_response, register_error_handlers
from backend.app.logging_config import configure_logging
from backend.app.monitoring.evaluator import Monitor
from backend.app.monitoring.request_metrics import RequestMetrics
from backend.app.routes import analyses, auth, health, incidents, monitoring, stats

logger = logging.getLogger("cyberguard.app")

# The dashboard (plain HTML, CSS and JavaScript) lives in <project root>/frontend.
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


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
    app.state.login_limiter = LoginLimiter()  # D-16: 5 failed sign-ins per username+IP in 15 min
    app.state.request_metrics = RequestMetrics()  # M1 response time, M2 error rate (MONITORING.md)
    app.state.monitor = Monitor(app.state.request_metrics, settings.database_url,
                                lambda: app.state.alerts)  # M1-M6 thresholds and metric alerts
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(analyses.router)
    app.include_router(incidents.router)
    app.include_router(stats.router)
    app.include_router(monitoring.router)

    @app.middleware("http")
    async def measure_api_requests(request, call_next):
        """M1/M2: time every /api/v1 request and keep its final status, handled 5xx included.
        The route template is recorded (never the raw path), so IDs do not end up in metrics."""
        if not request.url.path.startswith("/api/"):
            return await call_next(request)
        started = time.perf_counter()
        status = 500  # an exception escaping here becomes a 500 in the outer error middleware
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = request.scope.get("route")
            template = getattr(route, "path", None) or "<no route>"
            app.state.request_metrics.record(request.method, template, status,
                                             (time.perf_counter() - started) * 1000)
            try:  # thresholds are checked at most every 15 s; never breaks the request
                await run_in_threadpool(app.state.monitor.maybe_evaluate)
            except Exception:
                logger.exception("Metric check failed")

    @app.middleware("http")
    async def reject_foreign_origin(request, call_next):
        """CSRF defence in depth (D-16): the cookie is SameSite=Strict, and a state-changing request
        that says it comes from another site is refused. Requests without Origin (curl, tests) pass."""
        origin = request.headers.get("origin")
        if request.method not in SAFE_METHODS and origin is not None:
            own = f"{request.url.scheme}://{request.headers.get('host', '')}"
            if origin != own:
                return error_response(403, "FORBIDDEN_ORIGIN",
                                      "This request came from another website and was refused.")
        return await call_next(request)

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
