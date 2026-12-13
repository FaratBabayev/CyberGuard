"""Phase 11 security checklist, as automated tests.

Each test matches one line of the checklist in TEST_REPORT.md: secrets, upload bypass,
SQL injection, path traversal, error responses, browser headers and Telegram content.
"""
import importlib.util
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.alerts.rules import AlertService
from backend.app.config import Settings
from backend.app.db import connect
from backend.app.main import create_app
from backend.tests.ai_fakes import SAMPLES
from backend.tests.auth_helpers import offline_user, sign_in
from database.init_db import apply_schema

ROOT = Path(__file__).resolve().parents[2]
UNUSED_DATABASE_URL = "postgresql://cyberguard:unused@127.0.0.1:1/cyberguard_test"


def load_security_check():
    spec = importlib.util.spec_from_file_location("security_check", ROOT / "scripts" / "security_check.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["security_check"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def offline_client(tmp_path: Path) -> TestClient:
    """An app without a database, for checks that never reach PostgreSQL."""
    settings = Settings(database_url=UNUSED_DATABASE_URL, log_dir=tmp_path / "logs",
                        upload_dir=tmp_path / "uploads")
    return TestClient(offline_user(create_app(settings)), raise_server_exceptions=False)


# --- 1. Secrets (FR-29) ---

def test_project_contains_no_secrets_and_env_is_ignored():
    problems = load_security_check().run(ROOT)
    assert problems == [], "\n".join(problems)


def test_security_check_finds_planted_secrets(tmp_path: Path):
    """The scanner must really catch secrets. The fake values are built at runtime, so this
    file itself does not contain anything that looks like a secret."""
    check = load_security_check()
    telegram_like = "1234567890" + ":" + "A" * 35
    google_like = "AIza" + "B" * 35
    db_like = "postgresql://admin:" + "Real" + "Pass42@db.example.com/prod"
    (tmp_path / "config.py").write_text(f'TOKEN = "{telegram_like}"\nKEY = "{google_like}"\nURL = "{db_like}"\n')
    (tmp_path / "key.txt").write_text("-----BEGIN " + "RSA PRIVATE KEY-----\n")
    (tmp_path / ".gitignore").write_text("__pycache__/\n")
    (tmp_path / ".env.example").write_text("TELEGRAM_BOT_TOKEN=" + "abc\n")

    problems = check.run(tmp_path)
    joined = "\n".join(problems)
    for expected in ("Telegram bot token", "Google API key", "database URL with password", "private key",
                     ".gitignore does not ignore .env", "TELEGRAM_BOT_TOKEN must be empty"):
        assert expected in joined, expected
    assert telegram_like not in joined and google_like not in joined  # reports never print secrets


def test_security_check_skips_the_real_env_file(tmp_path: Path):
    check = load_security_check()
    (tmp_path / ".env").write_text("TELEGRAM_BOT_TOKEN=" + "1234567890" + ":" + "C" * 35 + "\n")
    (tmp_path / ".gitignore").write_text(".env\n")
    (tmp_path / ".env.example").write_text("TELEGRAM_BOT_TOKEN=\n")
    assert check.run(tmp_path) == []


# --- 2. Browser hardening ---

@pytest.mark.parametrize("path", ["/", "/incident.html", "/api/v1/does-not-exist", "/docs"])
def test_security_headers_on_every_response(offline_client: TestClient, path: str):
    headers = offline_client.get(path).headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "no-referrer"


# --- 3. Path traversal: only the frontend folder is served ---

@pytest.mark.parametrize("path", [
    "/%2e%2e/.env", "/..%2f.env", "/js/..%2f..%2f.env", "/%2e%2e/%2e%2e/etc/passwd",
    "/.env", "/.gitignore", "/backend/app/config.py", "/%2e%2e/backend/app/config.py",
])
def test_files_outside_the_frontend_are_never_served(offline_client: TestClient, path: str):
    response = offline_client.get(path)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


# --- 4. Error responses never include stack traces ---

def test_unexpected_errors_return_a_generic_message(tmp_path: Path):
    settings = Settings(database_url=UNUSED_DATABASE_URL, log_dir=tmp_path / "logs",
                        upload_dir=tmp_path / "uploads")
    app = create_app(settings)

    def boom():
        raise RuntimeError("secret internal detail at /srv/app/db.py line 42")

    app.add_api_route("/api/v1/test-boom", boom)
    app.router.routes.insert(0, app.router.routes.pop())  # before the frontend mount
    response = TestClient(app, raise_server_exceptions=False).get("/api/v1/test-boom")

    assert response.status_code == 500
    assert response.json() == {"success": False, "error": {
        "code": "INTERNAL_ERROR", "message": "An unexpected error occurred."}}
    for leaked in ("Traceback", "RuntimeError", "secret internal detail", "db.py"):
        assert leaked not in response.text

    # FR-23: the details go to the log instead, with the endpoint and the error type.
    log_text = (tmp_path / "logs" / "cyberguard.log").read_text(encoding="utf-8")
    assert "Unhandled error on GET /api/v1/test-boom (RuntimeError)" in log_text


def test_database_errors_do_not_reveal_the_connection_url(offline_client: TestClient):
    response = offline_client.get("/api/v1/incidents")
    assert response.status_code == 503
    assert "postgresql://" not in response.text and "unused" not in response.text


# --- 5. Upload checks cannot be bypassed (FR-02a, FR-02b) ---

@pytest.mark.parametrize("name", ["report.log.exe", "notes.LOG.php", "archive.txt.zip", "script.js",
                                  "noextension", ".log"])
def test_disguised_extensions_are_rejected(offline_client: TestClient, name: str):
    response = offline_client.post("/api/v1/analyses", files={"file": (name, b"hello\n", "text/plain")})
    assert response.status_code == 415, name


def test_very_long_and_path_like_filenames_are_rejected_or_shortened(offline_client: TestClient):
    long_exe = "a" * 400 + ".exe"
    assert offline_client.post("/api/v1/analyses", files={
        "file": (long_exe, b"x\n", "text/plain")}).status_code == 415


# --- 6. SQL injection through query parameters ---

@pytest.fixture
def db_client(empty_test_schema: str, tmp_path: Path) -> TestClient:
    apply_schema(empty_test_schema)
    settings = Settings(database_url=empty_test_schema, log_dir=tmp_path / "logs",
                        upload_dir=tmp_path / "uploads")
    client = sign_in(TestClient(create_app(settings)), "analyst")
    client.database_url = empty_test_schema
    return client


@pytest.mark.parametrize("query", [
    {"analysisId": "1 OR 1=1"},
    {"severity": "Low' OR '1'='1"},
    {"status": "Open; DROP TABLE incidents; --"},
    {"page": "1; DELETE FROM analyses"},
    {"limit": "100000"},
])
def test_injection_attempts_are_rejected_and_change_nothing(db_client: TestClient, query: dict):
    path = SAMPLES / "auth_sample.log"
    db_client.post("/api/v1/analyses", files={"file": (path.name, path.read_bytes(), "text/plain")})

    response = db_client.get("/api/v1/incidents", params=query)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    with connect(db_client.database_url) as connection:
        incidents, = connection.execute("SELECT count(*) FROM incidents").fetchone()
        analyses, = connection.execute("SELECT count(*) FROM analyses").fetchone()
    assert (incidents, analyses) == (3, 1)


def test_long_filename_with_folders_is_stored_short_and_flat(db_client: TestClient):
    raw = "C:\\fakepath\\..\\..\\" + "x" * 300 + ".log"
    content = (SAMPLES / "web_access_sample.log").read_bytes()
    result = db_client.post("/api/v1/analyses", files={"file": (raw, content, "text/plain")}).json()["data"]
    stored = result["originalFilename"]
    assert len(stored) <= 100 and stored.endswith(".log")
    assert "\\" not in stored and "/" not in stored and ".." not in stored


# --- 7. Telegram messages contain no raw log lines, usernames or full IPs ---

class FakeSender:
    configured = True

    def __init__(self):
        self.messages = []

    def send_alert(self, text: str) -> bool:
        self.messages.append(text)
        return True


def test_telegram_messages_contain_no_log_content(db_client: TestClient):
    sender = FakeSender()
    db_client.app.state.alerts = AlertService(sender, database_url=db_client.database_url,
                                              run_in_background=False)
    for name in ("auth_sample.log", "xss_test.log"):
        path = SAMPLES / name
        db_client.post("/api/v1/analyses", files={"file": (name, path.read_bytes(), "text/plain")})
    assert len(sender.messages) == 2  # the two Critical incidents in auth_sample.log

    with connect(db_client.database_url) as connection:
        usernames = {row[0] for row in connection.execute(
            "SELECT DISTINCT username FROM parsed_events WHERE username IS NOT NULL")}
        ips = {row[0] for row in connection.execute(
            "SELECT DISTINCT source_ip FROM parsed_events WHERE source_ip IS NOT NULL")}
    raw_lines = [line.strip() for name in ("auth_sample.log", "xss_test.log")
                 for line in (SAMPLES / name).read_text(encoding="utf-8").splitlines() if line.strip()]

    for message in sender.messages:
        for ip in ips:
            assert ip not in message
        for line in raw_lines:
            assert line not in message
        for username in usernames:
            assert f" {username} " not in f" {message} "
