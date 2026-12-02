"""Tests for the three log formats, field extraction, skipped lines and sample files (Phase 4).

These tests use no database.
"""
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from backend.app.services.log_formats import (
    MAX_LINE_LENGTH,
    ParsedEvent,
    parse_app_line,
    parse_line,
    parse_syslog_line,
    parse_web_line,
    parse_web_timestamp,
)
from backend.app.services.parser import parse_file, parse_lines

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
UTC = timezone.utc


# --- Format 1: authentication (syslog) ---

def test_syslog_failed_password_is_parsed():
    event = parse_syslog_line(
        "Jan 10 10:00:01 web01 sshd[1234]: Failed password for alice from 203.0.113.10 port 22 ssh2",
        2026,
    )
    assert event == ParsedEvent(
        occurred_at=datetime(2026, 1, 10, 10, 0, 1, tzinfo=UTC), log_level=None,
        event_type="login_failure", outcome="failure", username="alice",
        source_ip="203.0.113.10", endpoint=None, http_method=None, http_status=None,
        component=None, message="Failed password",
    )


def test_syslog_accepted_password_is_parsed_as_success():
    event = parse_syslog_line(
        "Jan 10 10:00:09 web01 sshd[1240]: Accepted password for alice from 203.0.113.10 port 22 ssh2",
        2026,
    )
    assert event.event_type == "login_success"
    assert event.outcome == "success"
    assert event.username == "alice"


def test_syslog_invalid_user_and_publickey_are_recognized():
    invalid = parse_syslog_line(
        "Jan 10 10:00:01 web01 sshd[1]: Failed password for invalid user admin from 192.0.2.5 port 9 ssh2",
        2026,
    )
    assert invalid.username == "admin"
    key = parse_syslog_line(
        "Jan 10 10:00:01 web01 sshd[1]: Accepted publickey for carol from 192.0.2.5 port 9 ssh2",
        2026,
    )
    assert key.event_type == "login_success"


def test_syslog_uses_upload_year_and_treats_time_as_utc():
    event = parse_syslog_line("Jan 10 10:00:01 web01 sshd[1]: Failed password for a from 192.0.2.1 port 1", 2031)
    assert event.occurred_at == datetime(2031, 1, 10, 10, 0, 1, tzinfo=UTC)


def test_syslog_single_digit_day_with_extra_space_is_parsed():
    event = parse_syslog_line("Feb  3 08:05:00 web01 sshd[1]: Failed password for a from 192.0.2.1 port 1", 2026)
    assert event.occurred_at == datetime(2026, 2, 3, 8, 5, 0, tzinfo=UTC)


def test_syslog_unknown_message_is_not_recognized():
    assert parse_syslog_line("Jan 10 10:00:07 web01 sshd[1]: Connection closed by 192.0.2.10 port 50001", 2026) is None


def test_syslog_impossible_date_is_not_recognized():
    assert parse_syslog_line("Feb 30 10:00:09 web01 sshd[1]: Failed password for z from 192.0.2.1 port 1", 2026) is None


def test_syslog_invalid_ip_is_not_recognized():
    assert parse_syslog_line("Jan 10 10:00:11 web01 sshd[1]: Failed password for z from 999.1.1.1 port 22", 2026) is None


# --- Format 2: application error log ---

def test_app_error_is_parsed_with_component_and_message():
    event = parse_app_line("2026-01-10 10:00:01 ERROR [payment] Connection to database timed out (code 1042)")
    assert event == ParsedEvent(
        occurred_at=datetime(2026, 1, 10, 10, 0, 1, tzinfo=UTC), log_level="ERROR",
        event_type="app_error", outcome=None, username=None, source_ip=None,
        endpoint=None, http_method=None, http_status=None, component="payment",
        message="Connection to database timed out (code 1042)",
    )


@pytest.mark.parametrize("level", ["ERROR", "CRITICAL", "FATAL"])
def test_error_levels_are_app_errors(level):
    event = parse_app_line(f"2026-01-10 10:00:01 {level} [auth] something failed")
    assert event.event_type == "app_error"


def test_info_and_warn_are_app_messages_not_errors():
    assert parse_app_line("2026-01-10 10:00:01 INFO [auth] Service started").event_type == "app_message"
    assert parse_app_line("2026-01-10 10:00:01 WARN [auth] Slow").event_type == "app_message"


def test_app_line_without_brackets_is_not_recognized():
    assert parse_app_line("2026-01-10 10:00:08 ERROR payment missing brackets") is None


def test_app_line_with_impossible_date_is_not_recognized():
    assert parse_app_line("2026-02-31 10:00:08 ERROR [payment] bad date") is None


# --- Format 3: web server access log ---

def test_web_line_is_parsed_with_method_endpoint_and_status():
    event = parse_web_line(
        '203.0.113.5 - - [10/Jan/2026:10:00:01 +0000] "GET /api/orders HTTP/1.1" 503 512'
    )
    assert event == ParsedEvent(
        occurred_at=datetime(2026, 1, 10, 10, 0, 1, tzinfo=UTC), log_level=None,
        event_type="http_request", outcome=None, username=None, source_ip="203.0.113.5",
        endpoint="/api/orders", http_method="GET", http_status=503, component=None, message=None,
    )


def test_web_user_is_extracted_when_present():
    event = parse_web_line('192.0.2.14 - bob [10/Jan/2026:10:04:33 +0000] "GET /api/cart HTTP/1.1" 200 640')
    assert event.username == "bob"


def test_web_query_string_is_removed_from_endpoint():
    event = parse_web_line('192.0.2.12 - - [10/Jan/2026:10:00:05 +0000] "GET /api/products?page=2 HTTP/1.1" 200 4410')
    assert event.endpoint == "/api/products"


def test_web_timezone_offset_is_converted_to_utc():
    event = parse_web_line('192.0.2.13 - - [10/Jan/2026:14:03:00 +0400] "GET /about.html HTTP/1.1" 200 1190')
    assert event.occurred_at == datetime(2026, 1, 10, 10, 3, 0, tzinfo=UTC)


def test_web_negative_offset_is_converted_to_utc():
    assert parse_web_timestamp("10/Jan/2026:05:00:00 -0500") == datetime(2026, 1, 10, 10, 0, 0, tzinfo=UTC)


def test_web_unknown_month_is_not_recognized():
    assert parse_web_line('203.0.113.5 - - [10/Xyz/2026:10:00:12 +0000] "GET /api HTTP/1.1" 200 12') is None


def test_web_status_out_of_range_is_not_recognized():
    assert parse_web_line('203.0.113.5 - - [10/Jan/2026:10:00:12 +0000] "GET /api HTTP/1.1" 099 12') is None


def test_web_line_without_protocol_is_still_recognized():
    event = parse_web_line('203.0.113.5 - - [10/Jan/2026:10:00:12 +0000] "GET /api" 200 12')
    assert event.endpoint == "/api"


# --- Mixed input, skipped lines, and missing fields ---

def test_parse_line_tries_every_format():
    assert parse_line("Jan 10 10:00:01 web01 sshd[1]: Accepted password for a from 192.0.2.1 port 1", 2026).event_type == "login_success"
    assert parse_line("2026-01-10 10:00:01 INFO [a] hello", 2026).event_type == "app_message"
    assert parse_line('192.0.2.1 - - [10/Jan/2026:10:00:01 +0000] "GET / HTTP/1.1" 200 1', 2026).event_type == "http_request"


def test_garbage_line_is_not_recognized():
    assert parse_line("this line is not a log entry at all", 2026) is None


def test_overlong_line_is_skipped_without_parsing():
    long_line = "Jan 10 10:00:01 web01 sshd[1]: Failed password for " + "a" * MAX_LINE_LENGTH + " from 192.0.2.1"
    assert parse_line(long_line, 2026) is None


def test_missing_fields_are_none_not_invented():
    syslog = parse_line("Jan 10 10:00:01 web01 sshd[1]: Failed password for a from 192.0.2.1 port 1", 2026)
    assert syslog.log_level is None and syslog.endpoint is None and syslog.http_status is None
    app = parse_line("2026-01-10 10:00:01 WARN [auth] slow", 2026)
    assert app.username is None and app.source_ip is None and app.outcome is None


def test_skipped_lines_are_counted_and_numbered():
    lines = ["Jan 10 10:00:01 web01 sshd[1]: Failed password for a from 192.0.2.1 port 1",
             "garbage", "Jan 10 10:00:02 web01 sshd[1]: Failed password for a from 192.0.2.1 port 1",
             "more garbage"]
    summary = parse_lines(lines, 2026)

    assert summary.total_lines == 4
    assert len(summary.events) == 2
    assert summary.skipped_lines == 2
    assert summary.skipped_line_numbers == [2, 4]


def test_blank_and_whitespace_lines_are_counted_but_not_skipped():
    lines = ["Jan 10 10:00:01 web01 sshd[1]: Failed password for a from 192.0.2.1 port 1",
             "", "   	  ", "garbage"]
    summary = parse_lines(lines, 2026)

    assert summary.total_lines == 4
    assert summary.skipped_lines == 1
    assert summary.skipped_line_numbers == [4]


def test_only_first_ten_skipped_line_numbers_are_reported():
    summary = parse_lines(["garbage"] * 25, 2026)

    assert summary.skipped_lines == 25
    assert summary.skipped_line_numbers == list(range(1, 11))


def test_zero_recognized_lines_gives_no_events():
    summary = parse_lines(["hello", "world"], 2026)
    assert summary.events == []


def test_parsed_event_has_no_raw_line_field():
    assert "raw" not in ParsedEvent.__dataclass_fields__
    assert "line" not in ParsedEvent.__dataclass_fields__


# --- Sample files (samples/README.md) ---

@pytest.mark.parametrize("name, total, parsed, skipped", [
    ("auth_sample.log", 74, 74, 0),
    ("app_error_sample.log", 21, 21, 0),
    ("web_access_sample.log", 26, 26, 0),
    ("mixed_with_invalid_lines.log", 13, 6, 6),
])
def test_sample_files_parse_as_documented(name, total, parsed, skipped):
    summary = parse_file(SAMPLES / name, 2026)

    assert summary.total_lines == total
    assert len(summary.events) == parsed
    assert summary.skipped_lines == skipped


def test_mixed_file_skipped_line_numbers_are_exact():
    summary = parse_file(SAMPLES / "mixed_with_invalid_lines.log", 2026)
    assert summary.skipped_line_numbers == [2, 5, 6, 7, 9, 10]


def test_bom_at_start_of_file_is_ignored(tmp_path: Path):
    path = tmp_path / "bom.log"
    path.write_bytes(b"\xef\xbb\xbfJan 10 10:00:01 web01 sshd[1]: Failed password for a from 192.0.2.1 port 1\n")

    summary = parse_file(path, 2026)

    assert len(summary.events) == 1


def test_windows_line_endings_are_handled(tmp_path: Path):
    path = tmp_path / "crlf.log"
    path.write_bytes(b"2026-01-10 10:00:01 ERROR [a] one\r\n2026-01-10 10:00:02 ERROR [a] two\r\n")

    summary = parse_file(path, 2026)

    assert [e.message for _, e in summary.events] == ["one", "two"]


def test_generated_five_mb_file_is_parsed_in_reasonable_time(tmp_path: Path):
    line = b"Jan 10 10:00:01 web01 sshd[1]: Failed password for alice from 203.0.113.9 port 22 ssh2\n"
    path = tmp_path / "five_mb.log"
    path.write_bytes(line * ((5 * 1024 * 1024) // len(line)))

    started = time.perf_counter()
    summary = parse_file(path, 2026)
    elapsed = time.perf_counter() - started

    assert len(summary.events) == summary.total_lines
    assert elapsed < 30, f"parsing took {elapsed:.1f} s"
