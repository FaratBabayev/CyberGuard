"""Sanitized AI payloads (FR-20): no raw lines, no usernames, no full IP addresses."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.app.ai.sanitizer import (UnsafePayload, analysis_payload, check_payload,
                                      incident_payload, mask_ip, scrub_text)
from backend.app.db import connect
from database.init_db import apply_schema

from backend.tests.ai_fakes import SAMPLES, FakeGemini, incident_ids, make_client, upload

SAMPLE_FILES = ["auth_sample.log", "app_error_sample.log", "web_access_sample.log",
                "mixed_with_invalid_lines.log", "xss_test.log"]
START = datetime(2026, 1, 10, 10, 5, tzinfo=timezone.utc)


def incident_row(**overrides) -> dict:
    row = {"id": 1, "analysis_id": 1, "incident_type": "FAILED_LOGIN_BURST", "severity": "Low",
           "peak_count": 6, "evidence_count": 6, "window_start": START,
           "window_end": START + timedelta(seconds=90), "source_ip": "198.51.100.23",
           "endpoint": None, "component": None, "normalized_message": None,
           "title": "Failed login burst from 198.51.100.23"}
    row.update(overrides)
    return row


# --- Unit tests (no database) ---

@pytest.mark.parametrize("ip, masked", [
    ("198.51.100.23", "198.51.x.x"),
    ("203.0.113.77", "203.0.x.x"),
    ("2001:db8::1", "2001:0db8:x:x:x:x:x:x"),
    ("not-an-ip", None),
    (None, None),
])
def test_mask_ip(ip, masked):
    assert mask_ip(ip) == masked


def test_scrub_text_removes_usernames_emails_and_ips():
    text = "Login failed for Bob (bob@example.com) from 192.0.2.10 and 2001:db8::5 at 10:00:01"
    cleaned = scrub_text(text, usernames=["bob"])
    assert "bob" not in cleaned.lower()
    assert "192.0.2.10" not in cleaned and "2001:db8::5" not in cleaned
    assert "<user>" in cleaned and "<email>" in cleaned and "192.0.x.x" in cleaned
    assert "10:00:01" in cleaned  # times are not addresses


def test_scrub_text_keeps_whole_words_only():
    assert scrub_text("bobby logged in", usernames=["bob"]) == "bobby logged in"


def test_incident_payload_has_rule_counts_window_and_masked_ip_only():
    payload = incident_payload(incident_row(), {"outcomes": {"failure": 6}}, usernames=["alice"])
    assert payload["detectionRule"].startswith("FR-06a")
    assert payload["severity"] == "Low"
    assert payload["peakCountInOneWindow"] == 6
    assert payload["durationSeconds"] == 90
    assert payload["sourceIpMasked"] == "198.51.x.x"
    assert payload["outcomeCounts"] == {"failure": 6}
    text = json.dumps(payload)
    assert "198.51.100.23" not in text      # full IP
    assert "title" not in payload           # the title contains the full IP
    assert "alice" not in text


def test_app_error_message_is_scrubbed_again():
    row = incident_row(incident_type="REPEATED_APP_ERROR", source_ip=None, component="payment",
                       normalized_message="Timeout for carol from 10.1.2.3")
    payload = incident_payload(row, {}, usernames=["carol"])
    assert payload["normalizedErrorMessage"] == "Timeout for <user> from 10.1.x.x"


def test_check_payload_refuses_leftover_username_or_full_ip():
    with pytest.raises(UnsafePayload):
        check_payload({"note": "seen user dave"}, usernames=["dave"])
    with pytest.raises(UnsafePayload):
        check_payload({"note": "from 203.0.113.9"}, usernames=[])
    with pytest.raises(UnsafePayload):
        check_payload({"note": "from 2001:db8::9"}, usernames=[])
    assert "198.51.x.x" in check_payload({"ip": "198.51.x.x", "at": "10:05:00"}, usernames=["dave"])


def test_analysis_payload_lists_most_severe_first_and_limits_to_ten():
    payloads = [{"severity": "Low", "peakCountInOneWindow": 5}] * 12 + [
        {"severity": "Critical", "peakCountInOneWindow": 52}]
    analysis = {"total_lines": 10, "event_count": 9, "skipped_lines": 1}
    result = analysis_payload(analysis, {"Low": 12, "Medium": 0, "High": 0, "Critical": 1}, 70, payloads)
    assert result["incidents"][0]["severity"] == "Critical"
    assert len(result["incidents"]) == 10
    assert result["incidentsNotListed"] == 3
    assert result["totalIncidents"] == 13


# --- End to end: what would really be sent for every sample file ---

def test_prompts_for_every_sample_contain_no_raw_lines_usernames_or_full_ips(empty_test_schema: str,
                                                                              tmp_path: Path):
    apply_schema(empty_test_schema)
    fake = FakeGemini()
    client = make_client(empty_test_schema, tmp_path, fake)

    for name in SAMPLE_FILES:
        analysis_id = upload(client, name)["analysisId"]
        for incident_id in incident_ids(client, analysis_id):
            assert client.post(f"/api/v1/incidents/{incident_id}/explanation").status_code == 200
        assert client.post(f"/api/v1/analyses/{analysis_id}/summary").status_code == 200

    with connect(empty_test_schema) as connection:
        usernames = {row[0] for row in connection.execute(
            "SELECT DISTINCT username FROM parsed_events WHERE username IS NOT NULL")}
        ips = {row[0] for row in connection.execute(
            "SELECT DISTINCT source_ip FROM parsed_events WHERE source_ip IS NOT NULL")}
    assert usernames and ips  # the check below must have something to look for

    raw_lines = [line.strip() for name in SAMPLE_FILES
                 for line in (SAMPLES / name).read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(fake.prompts) >= 10
    for prompt in fake.prompts:
        lowered = prompt.lower()
        for username in usernames:
            if len(username) >= 2:
                assert f'"{username.lower()}"' not in lowered and f" {username.lower()} " not in lowered, username
        for ip in ips:
            assert ip not in prompt, ip
        for line in raw_lines:
            assert line not in prompt
        assert "<script>" not in lowered  # the XSS usernames never leave the machine
