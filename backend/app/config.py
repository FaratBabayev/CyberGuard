"""Settings read from environment variables and a local .env file.

Environment variables win over values in .env. Secrets are never printed:
the database URL, the Gemini API key and the Telegram bot token are hidden from the
repr of Settings.
"""
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional

from dotenv import dotenv_values

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"
DEFAULT_LOG_DIR = PROJECT_ROOT / "logs"
DEFAULT_UPLOAD_DIR = PROJECT_ROOT / "uploads" / "tmp"
DEFAULT_MAX_UPLOAD_MB = 5
DEFAULT_AI_TIMEOUT_SECONDS = 20  # FR-21: no answer within 20 seconds counts as a failure
DEFAULT_SESSION_HOURS = 8        # D-16: one working day, then sign in again
ALLOWED_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
POSTGRES_URL_PREFIXES = ("postgresql://", "postgres://")


class ConfigError(RuntimeError):
    """A required setting is missing or has an invalid value. The message is safe to show."""


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    test_database_url: Optional[str] = field(default=None, repr=False)
    log_dir: Path = DEFAULT_LOG_DIR
    log_level: str = "INFO"
    max_upload_mb: int = DEFAULT_MAX_UPLOAD_MB
    upload_dir: Path = DEFAULT_UPLOAD_DIR
    # Gemini (Phase 9). No default model in code (D-06): it comes from GEMINI_MODEL.
    gemini_api_key: Optional[str] = field(default=None, repr=False)
    gemini_model: Optional[str] = None
    ai_timeout_seconds: int = DEFAULT_AI_TIMEOUT_SECONDS
    # Telegram alerts (Phase 10). Without both values, alerts are logged instead of sent.
    telegram_bot_token: Optional[str] = field(default=None, repr=False)
    telegram_chat_id: Optional[str] = field(default=None, repr=False)
    # Sign-in (D-16). COOKIE_SECURE=true adds the Secure flag; keep false for http://127.0.0.1.
    session_hours: int = DEFAULT_SESSION_HOURS
    cookie_secure: bool = False

    @property
    def max_upload_bytes(self) -> int:
        """Upload limit in bytes (D-13: 5 x 1024 x 1024 when MAX_UPLOAD_MB is 5)."""
        return self.max_upload_mb * 1024 * 1024


def _clean(values: Mapping[str, Optional[str]], name: str) -> Optional[str]:
    """Return the trimmed value, or None when the setting is missing or empty."""
    value = values.get(name)
    if value is None or not value.strip():
        return None
    return value.strip()


def load_settings(
    env_file: Optional[Path] = DEFAULT_ENV_FILE,
    environ: Optional[Mapping[str, str]] = None,
) -> Settings:
    """Build Settings from the .env file and the environment.

    env_file: path to a .env file, or None to skip the file.
    environ: values to use instead of os.environ (handy for tests).
    """
    file_values: dict = {}
    if env_file is not None and env_file.exists():
        file_values = {k: v for k, v in dotenv_values(env_file).items() if v is not None}

    source = os.environ if environ is None else environ
    values = {**file_values, **source}

    database_url = _clean(values, "DATABASE_URL")
    if database_url is None:
        raise ConfigError(
            "Missing required setting DATABASE_URL. Copy .env.example to .env and "
            "fill in DATABASE_URL, or set it as an environment variable."
        )
    if not database_url.startswith(POSTGRES_URL_PREFIXES):
        raise ConfigError(
            "DATABASE_URL must start with postgresql:// "
            "(format: postgresql://USER:PASSWORD@HOST:PORT/DATABASE)."
        )

    log_level = (_clean(values, "LOG_LEVEL") or "INFO").upper()
    if log_level not in ALLOWED_LOG_LEVELS:
        raise ConfigError(
            f"LOG_LEVEL must be one of {', '.join(ALLOWED_LOG_LEVELS)}."
        )

    log_dir_value = _clean(values, "LOG_DIR")
    log_dir = Path(log_dir_value) if log_dir_value else DEFAULT_LOG_DIR

    max_upload_mb = _positive_int(values, "MAX_UPLOAD_MB", DEFAULT_MAX_UPLOAD_MB)

    upload_dir_value = _clean(values, "UPLOAD_DIR")
    upload_dir = Path(upload_dir_value) if upload_dir_value else DEFAULT_UPLOAD_DIR

    return Settings(
        database_url=database_url,
        test_database_url=_clean(values, "TEST_DATABASE_URL"),
        log_dir=log_dir,
        log_level=log_level,
        max_upload_mb=max_upload_mb,
        upload_dir=upload_dir,
        gemini_api_key=_clean(values, "GEMINI_API_KEY"),
        gemini_model=_clean(values, "GEMINI_MODEL"),
        ai_timeout_seconds=_positive_int(values, "AI_TIMEOUT_SECONDS", DEFAULT_AI_TIMEOUT_SECONDS),
        telegram_bot_token=_clean(values, "TELEGRAM_BOT_TOKEN"),
        telegram_chat_id=_clean(values, "TELEGRAM_CHAT_ID"),
        session_hours=_positive_int(values, "SESSION_HOURS", DEFAULT_SESSION_HOURS),
        cookie_secure=_bool(values, "COOKIE_SECURE", False),
    )


def _bool(values: Mapping[str, Optional[str]], name: str, default: bool) -> bool:
    """Read true/false (also 1/0, yes/no), or use the default when it is not set."""
    raw = _clean(values, name)
    if raw is None:
        return default
    if raw.lower() in ("true", "1", "yes"):
        return True
    if raw.lower() in ("false", "0", "no"):
        return False
    raise ConfigError(f"{name} must be true or false.")


def _positive_int(values: Mapping[str, Optional[str]], name: str, default: int) -> int:
    """Read a whole number greater than zero, or use the default when it is not set."""
    raw = _clean(values, name)
    if raw is None:
        return default
    if not raw.isdigit() or int(raw) < 1:
        raise ConfigError(f"{name} must be a whole number greater than 0.")
    return int(raw)
