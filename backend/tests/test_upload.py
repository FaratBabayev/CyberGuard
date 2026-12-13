"""Tests for POST /api/v1/analyses: validation, temporary storage and cleanup (Phases 3 and 4).

Tests that need a stored analysis use TEST_DATABASE_URL. The others never reach the database.
"""
import asyncio
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import UploadFile

from backend.app.config import Settings
from backend.app.main import create_app
from backend.tests.auth_helpers import offline_user, sign_in
from backend.app.services.upload_service import UploadLimits, handle_upload
from backend.app.services.upload_validator import sanitize_filename
from database.init_db import apply_schema

# Used only by tests that must not reach the database (rejected before saving, or no database).
UNUSED_DATABASE_URL = "postgresql://unused@127.0.0.1:1/cyberguard_test"
FIVE_MB = 5 * 1024 * 1024
# A line the Phase 4 parser recognizes (authentication format).
VALID_LINE = b"Jan 10 10:00:01 web01 sshd[1]: Failed password for alice from 203.0.113.9 port 22 ssh2\n"


@pytest.fixture
def db_url(empty_test_schema: str) -> str:
    """The test database with all tables created and empty."""
    apply_schema(empty_test_schema)
    return empty_test_schema


def _client(tmp_path: Path, database_url: str = UNUSED_DATABASE_URL) -> TestClient:
    settings = Settings(
        database_url=database_url,
        log_dir=tmp_path / "logs",
        upload_dir=tmp_path / "tmp",
    )
    if database_url == UNUSED_DATABASE_URL:  # no database: sign-in cannot work, use a fixed user
        return TestClient(offline_user(create_app(settings)))
    return sign_in(TestClient(create_app(settings)), "analyst")


def _post(client: TestClient, filename: str, content: bytes):
    return client.post(
        "/api/v1/analyses",
        files={"file": (filename, content, "text/plain")},
    )


def _temp_files(tmp_path: Path) -> list:
    folder = tmp_path / "tmp"
    return list(folder.iterdir()) if folder.exists() else []


# --- Extension (FR-02a) ---

@pytest.mark.parametrize("filename", ["auth.log", "app.txt", "UPPER.LOG", "Mixed.Txt"])
def test_log_and_txt_extensions_are_accepted(tmp_path: Path, db_url: str, filename: str):
    response = _post(_client(tmp_path, db_url), filename, VALID_LINE)

    assert response.status_code == 201
    assert response.json()["data"]["originalFilename"] == filename


@pytest.mark.parametrize("filename", ["data.csv", "tool.exe", "noextension", "file.log.exe"])
def test_other_extensions_are_rejected_with_reason(tmp_path: Path, filename: str):
    response = _post(_client(tmp_path), filename, VALID_LINE)

    assert response.status_code == 415
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "UNSUPPORTED_FILE_TYPE"
    assert "Only .log and .txt" in body["error"]["message"]


# --- Size (FR-02b, D-13) ---

def test_exactly_five_mb_is_accepted(tmp_path: Path, db_url: str):
    # Whole valid lines, padded to exactly 5 MB. The padding is one unrecognized line.
    content = VALID_LINE * (FIVE_MB // len(VALID_LINE))
    content += b"x" * (FIVE_MB - len(content))
    assert len(content) == FIVE_MB

    response = _post(_client(tmp_path, db_url), "big.log", content)

    assert response.status_code == 201
    assert response.json()["data"]["sizeBytes"] == FIVE_MB


def test_oversized_content_length_is_rejected_before_body_is_read(tmp_path: Path):
    # The body is deliberately not valid multipart. A 413 proves the header check ran first:
    # a body parse would have failed with a different error.
    declared = FIVE_MB + 100 * 1024  # beyond the 64 KB overhead margin
    response = _client(tmp_path).post(
        "/api/v1/analyses",
        content=b"not a multipart body",
        headers={"Content-Type": "multipart/form-data; boundary=x",
                 "Content-Length": str(declared)},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"
    assert not (tmp_path / "tmp").exists()  # nothing was written


def test_five_mb_plus_one_byte_is_rejected_with_5_mb_message(tmp_path: Path):
    content = b"a" * (FIVE_MB + 1)

    response = _post(_client(tmp_path), "too-big.log", content)

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"
    assert "5 MB" in response.json()["error"]["message"]
    assert _temp_files(tmp_path) == []


# --- Content ---

def test_empty_file_is_rejected(tmp_path: Path):
    response = _post(_client(tmp_path), "empty.log", b"")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "EMPTY_FILE"
    assert _temp_files(tmp_path) == []


def test_binary_content_with_nul_bytes_is_rejected(tmp_path: Path):
    response = _post(_client(tmp_path), "image.log", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "NOT_TEXT_FILE"
    assert _temp_files(tmp_path) == []


def test_invalid_utf8_is_rejected(tmp_path: Path):
    response = _post(_client(tmp_path), "latin.log", b"caf\xe9 failed login\n")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "NOT_TEXT_FILE"


def test_utf8_with_byte_order_mark_is_accepted(tmp_path: Path, db_url: str):
    response = _post(_client(tmp_path, db_url), "bom.log", b"\xef\xbb\xbf" + VALID_LINE)

    assert response.status_code == 201
    assert response.json()["data"]["parsedEvents"] == 1


def test_file_with_no_recognized_lines_is_rejected_with_422(tmp_path: Path):
    response = _post(_client(tmp_path), "garbage.log", b"hello\nthis is not a log\n")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "NO_RECOGNIZABLE_EVENTS"
    assert _temp_files(tmp_path) == []


def test_database_unavailable_returns_503_and_leaves_no_temp_file(tmp_path: Path):
    response = _post(_client(tmp_path, UNUSED_DATABASE_URL), "ok.log", VALID_LINE)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert _temp_files(tmp_path) == []


def test_response_gives_analysis_id_and_counts(tmp_path: Path, db_url: str):
    content = VALID_LINE + b"not a log line\n" + VALID_LINE
    data = _post(_client(tmp_path, db_url), "two.log", content).json()["data"]

    assert isinstance(data["analysisId"], int)
    assert data["status"] == "completed"
    assert data["totalLines"] == 3
    assert data["parsedEvents"] == 2
    assert data["skippedLines"] == 1
    assert data["skippedLineNumbers"] == [2]


# --- Filename safety ---

def test_path_traversal_filename_is_stored_as_plain_name(tmp_path: Path, db_url: str):
    response = _post(_client(tmp_path, db_url), "../../evil.log", VALID_LINE)

    assert response.status_code == 201
    assert response.json()["data"]["originalFilename"] == "evil.log"
    assert _temp_files(tmp_path) == []


def test_temporary_file_name_is_random_and_inside_upload_folder(tmp_path: Path):
    seen = {}

    def capture(temp_path: Path, original_name: str, size: int) -> str:
        seen["path"] = temp_path
        seen["exists"] = temp_path.exists()
        seen["size"] = temp_path.stat().st_size
        return original_name

    upload_dir = tmp_path / "tmp"
    limits = UploadLimits(max_bytes=FIVE_MB, max_mb=5, upload_dir=upload_dir)
    upload = UploadFile(file=io.BytesIO(VALID_LINE), filename="..\\..\\evil.log")

    result = asyncio.run(handle_upload(upload, limits, capture))

    assert result == "evil.log"
    assert seen["path"].parent == upload_dir
    assert "evil" not in seen["path"].name
    assert seen["exists"] is True
    assert seen["size"] == len(VALID_LINE)
    assert not seen["path"].exists()


@pytest.mark.parametrize("raw, expected", [
    ("../../evil.log", "evil.log"),
    ("..\\..\\evil.log", "evil.log"),
    ("/etc/passwd.log", "passwd.log"),
    ("my file (1).log", "my file _1_.log"),
    (None, "upload"),
    ("", "upload"),
    ("...", "upload"),
])
def test_sanitize_filename(raw, expected):
    assert sanitize_filename(raw) == expected


def test_openapi_declares_file_picker_for_upload_endpoint(tmp_path: Path):
    schema = _client(tmp_path).get("/openapi.json").json()

    body = schema["paths"]["/api/v1/analyses"]["post"]["requestBody"]
    multipart = body["content"]["multipart/form-data"]["schema"]
    assert body["required"] is True
    assert multipart["required"] == ["file"]
    assert multipart["properties"]["file"] == {"type": "string", "format": "binary"}


# --- Temporary folder cleanup (FR-16) ---

def test_temp_folder_is_empty_after_success(tmp_path: Path, db_url: str):
    _post(_client(tmp_path, db_url), "ok.log", VALID_LINE)

    assert _temp_files(tmp_path) == []


def test_temp_file_is_deleted_when_processing_fails(tmp_path: Path):
    def fail(temp_path: Path, original_name: str, size: int):
        raise RuntimeError("simulated parser failure")

    limits = UploadLimits(max_bytes=FIVE_MB, max_mb=5, upload_dir=tmp_path / "tmp")
    upload = UploadFile(file=io.BytesIO(VALID_LINE), filename="ok.log")

    with pytest.raises(RuntimeError):
        asyncio.run(handle_upload(upload, limits, fail))

    assert _temp_files(tmp_path) == []


def test_each_failure_kind_leaves_temp_folder_empty(tmp_path: Path):
    client = _client(tmp_path)
    cases = [
        ("data.csv", VALID_LINE),
        ("empty.log", b""),
        ("binary.log", b"\x00\x01\x02"),
        ("too-big.log", b"a" * (FIVE_MB + 1)),
        ("garbage.log", b"no events here\n"),
        ("db-down.log", VALID_LINE),  # uses UNUSED_DATABASE_URL, so the save fails
    ]
    for filename, content in cases:
        assert _post(client, filename, content).status_code >= 400
        assert _temp_files(tmp_path) == [], f"temp file left after {filename}"


def test_rejection_is_logged_with_code_but_not_filename(tmp_path: Path):
    _post(_client(tmp_path), "secret-user-name.csv", VALID_LINE)

    log_text = (tmp_path / "logs" / "cyberguard.log").read_text(encoding="utf-8")
    assert "Upload rejected (UNSUPPORTED_FILE_TYPE)" in log_text
    assert "secret-user-name" not in log_text
