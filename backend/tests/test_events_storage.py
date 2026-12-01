"""Tests for saving analyses and parsed events in cyberguard_test (Phase 4, FR-16).

These tests use TEST_DATABASE_URL only.
"""
import json
import time
from pathlib import Path

import pytest

from backend.app.db import connect
from backend.app.errors import ApiError
from backend.app.services.analysis_service import save_parsed_upload
from database.init_db import apply_schema

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


@pytest.fixture
def db_url(empty_test_schema: str) -> str:
    apply_schema(empty_test_schema)
    return empty_test_schema


def _save(path: Path, name: str, database_url: str) -> dict:
    return save_parsed_upload(path, name, path.stat().st_size,
                              database_url=database_url, upload_year=2026)


def _scalar(database_url: str, sql: str):
    with connect(database_url) as connection:
        return connection.execute(sql).fetchone()[0]


def test_analysis_and_events_are_saved_with_correct_counts(db_url: str):
    result = _save(SAMPLES / "mixed_with_invalid_lines.log", "mixed.log", db_url)

    assert result["parsedEvents"] == 6
    assert result["skippedLines"] == 6
    assert result["skippedLineNumbers"] == [2, 5, 6, 7, 9, 10]

    analysis = json.loads(_scalar(
        db_url, f"SELECT row_to_json(a)::text FROM analyses a WHERE id = {result['analysisId']}"))
    assert analysis["total_lines"] == 13
    assert analysis["skipped_lines"] == 6
    assert analysis["event_count"] == 6
    assert analysis["status"] == "completed"
    assert analysis["original_filename"] == "mixed.log"
    assert _scalar(db_url, f"SELECT count(*) FROM parsed_events WHERE analysis_id = {result['analysisId']}") == 6


@pytest.mark.parametrize("name, expected_events", [
    ("auth_sample.log", 74),
    ("app_error_sample.log", 21),
    ("web_access_sample.log", 26),
])
def test_sample_files_store_every_recognized_event(db_url: str, name: str, expected_events: int):
    result = _save(SAMPLES / name, name, db_url)

    assert _scalar(db_url, f"SELECT count(*) FROM parsed_events WHERE analysis_id = {result['analysisId']}") == expected_events


def test_raw_lines_and_host_names_are_not_stored(db_url: str):
    result = _save(SAMPLES / "mixed_with_invalid_lines.log", "mixed.log", db_url)

    # Host name and process ID appear only in the raw syslog line, never in extracted fields.
    stored_text = _scalar(db_url, f"SELECT string_agg(row_to_json(e)::text, ' ') FROM parsed_events e "
                                  f"WHERE analysis_id = {result['analysisId']}")
    assert "web01" not in stored_text
    assert "sshd[3001]" not in stored_text
    # A whole raw line is never stored, not even as the message.
    raw_line = "Jan 10 10:00:01 web01 sshd[3001]: Accepted password for alice from 192.0.2.10 port 50001 ssh2"
    assert raw_line not in stored_text


def test_extracted_fields_are_stored_in_their_columns(db_url: str):
    result = _save(SAMPLES / "auth_sample.log", "auth.log", db_url)
    row = _scalar(db_url, f"""
        SELECT row_to_json(e)::text FROM parsed_events e
        WHERE analysis_id = {result['analysisId']} AND username = 'alice' AND outcome = 'failure'
        ORDER BY line_number LIMIT 1
    """)
    event = json.loads(row)
    assert event["source_ip"] == "198.51.100.23"
    assert event["event_type"] == "login_failure"
    assert event["message"] == "Failed password"


def test_zero_recognized_lines_save_nothing(db_url: str, tmp_path: Path):
    path = tmp_path / "garbage.log"
    path.write_text("nothing useful here\nand here\n", encoding="utf-8")

    with pytest.raises(ApiError) as info:
        _save(path, "garbage.log", db_url)

    assert info.value.code == "NO_RECOGNIZABLE_EVENTS"
    assert info.value.status_code == 422
    assert _scalar(db_url, "SELECT count(*) FROM analyses") == 0
    assert _scalar(db_url, "SELECT count(*) FROM parsed_events") == 0


def test_generated_five_mb_file_is_saved_in_reasonable_time(db_url: str, tmp_path: Path):
    line = b"Jan 10 10:00:01 web01 sshd[1]: Failed password for alice from 203.0.113.9 port 22 ssh2\n"
    path = tmp_path / "five_mb.log"
    path.write_bytes(line * ((5 * 1024 * 1024) // len(line)))
    expected = path.read_bytes().count(b"\n")

    started = time.perf_counter()
    result = _save(path, "five_mb.log", db_url)
    elapsed = time.perf_counter() - started

    assert result["parsedEvents"] == expected
    assert _scalar(db_url, f"SELECT count(*) FROM parsed_events WHERE analysis_id = {result['analysisId']}") == expected
    assert elapsed < 60, f"save took {elapsed:.1f} s"

