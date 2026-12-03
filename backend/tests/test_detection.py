"""Tests for detection rules FR-06a to FR-06d, severity, normalization and the sample files.

Pure tests: they build events in memory or parse the sample files. No database is used.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.app.services.burst_windows import find_bursts
from backend.app.services.detection_rules import (
    FAILED_LOGIN_BURST,
    LOGIN_SUCCESS_AFTER_FAILURES,
    REPEATED_APP_ERROR,
    REPEATED_SERVER_ERROR,
    detect_all,
)
from backend.app.services.log_formats import ParsedEvent
from backend.app.services.normalizer import normalize_endpoint, normalize_message
from backend.app.services.parser import parse_file
from backend.app.services.severity import severity_for_count

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
UTC = timezone.utc
BASE = datetime(2026, 1, 10, 10, 0, 0, tzinfo=UTC)


def at(seconds: float) -> datetime:
    return BASE + timedelta(seconds=seconds)


def failure(event_id, seconds, ip="198.51.100.9", user="alice"):
    return (event_id, ParsedEvent(
        occurred_at=at(seconds), log_level=None, event_type="login_failure", outcome="failure",
        username=user, source_ip=ip, endpoint=None, http_method=None, http_status=None,
        component=None, message="Failed password"))


def success(event_id, seconds, ip="198.51.100.9", user="alice"):
    return (event_id, ParsedEvent(
        occurred_at=at(seconds), log_level=None, event_type="login_success", outcome="success",
        username=user, source_ip=ip, endpoint=None, http_method=None, http_status=None,
        component=None, message="Accepted login"))


def app_error(event_id, seconds, message, component="payment"):
    return (event_id, ParsedEvent(
        occurred_at=at(seconds), log_level="ERROR", event_type="app_error", outcome=None,
        username=None, source_ip=None, endpoint=None, http_method=None, http_status=None,
        component=component, message=message))


def server_error(event_id, seconds, endpoint, status=503):
    return (event_id, ParsedEvent(
        occurred_at=at(seconds), log_level=None, event_type="http_request", outcome=None,
        username=None, source_ip="192.0.2.1", endpoint=endpoint, http_method="GET",
        http_status=status, component=None, message=None))


def types(incidents):
    return sorted(inc.incident_type for inc in incidents)


# --- FR-06a failed login bursts ---

def test_four_failed_logins_create_nothing():
    events = [failure(i, i * 10) for i in range(4)]
    assert detect_all(events) == []


def test_five_failed_logins_create_one_low_incident():
    events = [failure(i, i * 10) for i in range(5)]
    incidents = detect_all(events)

    assert types(incidents) == [FAILED_LOGIN_BURST]
    assert incidents[0].severity == "Low"
    assert incidents[0].source_ip == "198.51.100.9"
    assert incidents[0].event_count == 5


def test_failures_exactly_two_minutes_apart_count():
    assert len(detect_all([failure(i, t) for i, t in enumerate([0, 30, 60, 90, 120])])) == 1


def test_failures_two_minutes_and_one_second_apart_do_not_count():
    assert detect_all([failure(i, t) for i, t in enumerate([0, 30, 60, 90, 121])]) == []


@pytest.mark.parametrize("count, expected", [
    (9, "Low"), (10, "Medium"), (19, "Medium"), (20, "High"), (49, "High"), (50, "Critical"),
])
def test_failed_login_severity_boundaries(count, expected):
    events = [failure(i, i) for i in range(count)]  # one per second, all in one window
    incidents = detect_all(events)

    assert len(incidents) == 1
    assert incidents[0].event_count == count
    assert incidents[0].severity == expected


def test_one_long_burst_creates_one_incident_not_many():
    # One failure every 20 s for 10 minutes: many overlapping windows, one burst.
    events = [failure(i, i * 20) for i in range(30)]
    incidents = [inc for inc in detect_all(events) if inc.incident_type == FAILED_LOGIN_BURST]

    assert len(incidents) == 1
    assert incidents[0].event_count == 7          # most in any 2-minute window (0..120 s)
    assert len(incidents[0].evidence_event_ids) == 30  # every event in the burst is evidence


def test_separate_bursts_from_one_ip_create_separate_incidents():
    first = [failure(i, i * 10) for i in range(5)]
    second = [failure(10 + i, 1000 + i * 10) for i in range(5)]  # 15 minutes later
    incidents = [inc for inc in detect_all(first + second) if inc.incident_type == FAILED_LOGIN_BURST]
    assert len(incidents) == 2


def test_different_ips_are_not_mixed_together():
    events = []
    for i in range(4):
        events.append(failure(i, i * 10, ip="198.51.100.1"))
        events.append(failure(10 + i, i * 10 + 5, ip="198.51.100.2"))
    assert detect_all(events) == []  # 4 + 4 failures, none from one IP


def test_each_ip_with_five_failures_gets_its_own_incident():
    events = [failure(i, i * 10, ip="198.51.100.1") for i in range(5)]
    events += [failure(10 + i, i * 10 + 5, ip="198.51.100.2") for i in range(5)]
    incidents = detect_all(events)
    assert sorted(inc.source_ip for inc in incidents) == ["198.51.100.1", "198.51.100.2"]


def test_failures_without_ip_or_time_are_not_used():
    no_ip = [(i, ParsedEvent(at(i), None, "login_failure", "failure", "a", None, None, None,
                             None, None, "x")) for i in range(6)]
    no_time = [(i, ParsedEvent(None, None, "login_failure", "failure", "a", "198.51.100.9", None,
                               None, None, None, "x")) for i in range(6)]
    assert detect_all(no_ip + no_time) == []


# --- FR-06d success after failures ---

def test_success_after_four_failures_is_not_flagged():
    events = [failure(i, i * 10) for i in range(4)] + [success(10, 50)]
    assert LOGIN_SUCCESS_AFTER_FAILURES not in types(detect_all(events))


def test_success_after_five_failures_is_critical_and_separate_from_burst():
    events = [failure(i, i * 10) for i in range(5)] + [success(10, 60)]
    incidents = detect_all(events)

    assert types(incidents) == sorted([FAILED_LOGIN_BURST, LOGIN_SUCCESS_AFTER_FAILURES])
    after = next(inc for inc in incidents if inc.incident_type == LOGIN_SUCCESS_AFTER_FAILURES)
    assert after.severity == "Critical"
    assert 10 in after.evidence_event_ids  # the success itself is evidence


def test_success_exactly_two_minutes_after_failures_is_flagged():
    failures = [failure(i, i * 10) for i in range(5)]  # 0..40 s
    assert LOGIN_SUCCESS_AFTER_FAILURES in types(detect_all(failures + [success(10, 120)]))
    assert LOGIN_SUCCESS_AFTER_FAILURES not in types(detect_all(failures + [success(10, 121)]))


def test_successes_close_together_after_one_burst_are_one_incident():
    failures = [failure(i, i * 10) for i in range(5)]
    events = failures + [success(10, 50), success(11, 100)]
    after = [inc for inc in detect_all(events) if inc.incident_type == LOGIN_SUCCESS_AFTER_FAILURES]
    assert len(after) == 1
    assert after[0].summary["successEvents"] == 2


def test_success_from_ip_without_failures_is_not_flagged():
    assert detect_all([success(1, 10, ip="203.0.113.5")]) == []


# --- FR-06b repeated application errors ---

def test_four_identical_app_errors_create_nothing():
    events = [app_error(i, i * 30, "Connection timed out (code 1042)") for i in range(4)]
    assert detect_all(events) == []


def test_five_identical_app_errors_create_one_low_incident():
    events = [app_error(i, i * 30, "Connection timed out (code 1042)") for i in range(5)]
    incidents = detect_all(events)

    assert types(incidents) == [REPEATED_APP_ERROR]
    assert incidents[0].severity == "Low"
    assert incidents[0].component == "payment"


def test_app_errors_exactly_five_minutes_apart_count():
    assert len(detect_all([app_error(i, t, "boom") for i, t in enumerate([0, 75, 150, 225, 300])])) == 1


def test_app_errors_five_minutes_and_one_second_apart_do_not_count():
    assert detect_all([app_error(i, t, "boom") for i, t in enumerate([0, 75, 150, 225, 301])]) == []


def test_same_message_in_different_components_is_not_mixed():
    events = [app_error(i, i * 30, "timeout", component="payment") for i in range(3)]
    events += [app_error(10 + i, i * 30, "timeout", component="auth") for i in range(3)]
    assert detect_all(events) == []


def test_errors_differing_only_by_id_or_username_are_grouped():
    messages = [
        "Login failed for user alice from 203.0.113.9 (session 4f9c2a1b)",
        "Login failed for user bob from 198.51.100.7 (session 9d8e7f6a)",
        "Login failed for user carol from 192.0.2.44 (session 1a2b3c4d)",
        "Login failed for user dave from 192.0.2.45 (session 5e6f7a8b)",
        "Login failed for user erin from 192.0.2.46 (session 0c1d2e3f)",
    ]
    incidents = detect_all([app_error(i, i * 30, m) for i, m in enumerate(messages)])

    assert types(incidents) == [REPEATED_APP_ERROR]
    normalized = incidents[0].normalized_message
    assert normalized == "Login failed for user <user> from <ip> (session <hex>)"
    for leaked in ["alice", "bob", "203.0.113", "198.51.100", "4f9c2a1b"]:
        assert leaked not in normalized


# --- Normalization ---

@pytest.mark.parametrize("raw, expected", [
    ("Connection to database timed out (code 1042)",
     "Connection to database timed out (code <n>)"),
    ("Request from 203.0.113.9 rejected", "Request from <ip> rejected"),
    ("Mail to jane.doe@example.com failed", "Mail to <email> failed"),
    ("Job 123e4567-e89b-12d3-a456-426614174000 stuck", "Job <uuid> stuck"),
    ("Token 9f8e7d6c5b4a stale", "Token <hex> stale"),
    ("Retry for user alice", "Retry for user <user>"),
    ("Retry for user=bob", "Retry for user=<user>"),
    ("Denied for account 'carol'", "Denied for account '<user>'"),
    ("Order  1001   failed", "Order <n> failed"),
    ("Plain text without ids", "Plain text without ids"),
])
def test_normalize_message(raw, expected):
    assert normalize_message(raw) == expected


def test_normalize_endpoint_replaces_numeric_segments_and_drops_query():
    assert normalize_endpoint("/api/orders/77") == "/api/orders/{id}"
    assert normalize_endpoint("/api/products?page=2") == "/api/products"
    assert normalize_endpoint("/api/users/5/orders/9") == "/api/users/{id}/orders/{id}"


# --- FR-06c repeated server errors ---

def test_four_server_errors_create_nothing():
    events = [server_error(i, i * 60, "/api/orders") for i in range(4)]
    assert detect_all(events) == []


def test_five_server_errors_on_one_endpoint_create_one_low_incident():
    events = [server_error(i, i * 60, "/api/orders") for i in range(5)]
    incidents = detect_all(events)

    assert types(incidents) == [REPEATED_SERVER_ERROR]
    assert incidents[0].endpoint == "/api/orders"
    assert incidents[0].severity == "Low"


def test_server_errors_exactly_five_minutes_apart_count():
    events = [server_error(i, t, "/api/orders") for i, t in enumerate([0, 75, 150, 225, 300])]
    assert len(detect_all(events)) == 1


def test_server_errors_five_minutes_and_one_second_apart_do_not_count():
    events = [server_error(i, t, "/api/orders") for i, t in enumerate([0, 75, 150, 225, 301])]
    assert detect_all(events) == []


def test_numeric_ids_in_endpoint_are_grouped():
    events = [server_error(i, i * 30, f"/api/orders/{i + 1}") for i in range(5)]
    incidents = detect_all(events)
    assert len(incidents) == 1
    assert incidents[0].endpoint == "/api/orders/{id}"


def test_client_errors_are_not_server_errors():
    events = [server_error(i, i * 30, "/missing", status=404) for i in range(5)]
    assert detect_all(events) == []


def test_different_endpoints_are_not_mixed():
    events = [server_error(i, i * 30, "/api/orders") for i in range(3)]
    events += [server_error(10 + i, i * 30, "/api/cart") for i in range(3)]
    assert detect_all(events) == []


# --- Severity and window helpers ---

@pytest.mark.parametrize("count, severity", [
    (5, "Low"), (9, "Low"), (10, "Medium"), (19, "Medium"),
    (20, "High"), (49, "High"), (50, "Critical"), (500, "Critical"),
])
def test_severity_bands(count, severity):
    assert severity_for_count(count) == severity


def test_severity_below_five_is_rejected():
    with pytest.raises(ValueError):
        severity_for_count(4)


def test_find_bursts_reports_peak_and_members():
    entries = [(at(0), "a"), (at(10), "b"), (at(20), "c"), (at(30), "d"), (at(40), "e")]
    bursts = find_bursts(entries, timedelta(minutes=2), 5)
    assert len(bursts) == 1
    assert bursts[0].peak_count == 5
    assert bursts[0].payloads == ("a", "b", "c", "d", "e")


# --- Sample files (samples/README.md) ---

def _sample_events(name: str):
    summary = parse_file(SAMPLES / name, 2026)
    return summary.events


def _signature(incidents):
    return sorted((inc.incident_type, inc.source_ip, inc.endpoint, inc.severity, inc.event_count)
                  for inc in incidents)


def test_auth_sample_produces_the_documented_incidents():
    incidents = detect_all(_sample_events("auth_sample.log"))

    assert _signature(incidents) == sorted([
        (FAILED_LOGIN_BURST, "198.51.100.23", None, "Low", 6),
        (LOGIN_SUCCESS_AFTER_FAILURES, "198.51.100.23", None, "Critical", 6),
        (FAILED_LOGIN_BURST, "203.0.113.77", None, "Critical", 52),
    ])


def test_auth_sample_flags_only_the_evidence_events():
    incidents = detect_all(_sample_events("auth_sample.log"))
    suspicious = {event_id for inc in incidents for event_id in inc.evidence_event_ids}
    assert len(suspicious) == 59  # 6 + 52 failures, plus the 1 success after failures


def test_app_error_sample_produces_one_incident():
    incidents = detect_all(_sample_events("app_error_sample.log"))

    assert _signature(incidents) == [(REPEATED_APP_ERROR, None, None, "Low", 6)]
    assert incidents[0].component == "payment"
    assert incidents[0].normalized_message == "Connection to database timed out (code <n>)"


def test_web_sample_produces_one_incident():
    incidents = detect_all(_sample_events("web_access_sample.log"))

    assert _signature(incidents) == [(REPEATED_SERVER_ERROR, None, "/api/orders", "Low", 5)]


def test_mixed_sample_produces_no_incidents():
    assert detect_all(_sample_events("mixed_with_invalid_lines.log")) == []


# --- Known usernames and IPv6 (Phase 5 review) ---

@pytest.mark.parametrize("message, expected", [
    ("Login failed for bob", "Login failed for <user>"),
    ("bob's session expired", "<user>'s session expired"),
    ("Session of BOB expired", "Session of <user> expired"),
    ("bob", "<user>"),
    ("bobby logged in", "bobby logged in"),  # whole words only
])
def test_known_username_is_masked_in_any_wording(message, expected):
    assert normalize_message(message, {"bob"}) == expected


def test_one_letter_names_are_not_treated_as_usernames():
    assert normalize_message("a retry for a job", {"a"}) == "a retry for a job"


def test_username_from_another_event_in_the_analysis_is_masked_in_error_messages():
    # "bob" only appears as a username on a login event. The app errors say "bob" in plain text.
    events = [success(1, 0, ip="192.0.2.50", user="bob")]
    events += [app_error(10 + i, i * 30, "Login failed for bob") for i in range(5)]

    incidents = detect_all(events)
    errors = [inc for inc in incidents if inc.incident_type == REPEATED_APP_ERROR]

    assert len(errors) == 1
    assert errors[0].normalized_message == "Login failed for <user>"
    assert "bob" not in errors[0].normalized_message


def test_bobs_session_wording_is_grouped_and_masked():
    events = [success(1, 0, ip="192.0.2.50", user="bob")]
    events += [app_error(10 + i, i * 30, "bob's session expired") for i in range(5)]

    errors = [inc for inc in detect_all(events) if inc.incident_type == REPEATED_APP_ERROR]

    assert len(errors) == 1
    assert errors[0].normalized_message == "<user>'s session expired"


@pytest.mark.parametrize("message, expected", [
    ("Connection from 2001:db8::1 refused", "Connection from <ip> refused"),
    ("Peer 2001:0db8:0000:0000:0000:0000:0000:0001 gone", "Peer <ip> gone"),
    ("Client fe80::1 timed out", "Client <ip> timed out"),
])
def test_ipv6_addresses_are_masked(message, expected):
    assert normalize_message(message) == expected


def test_times_are_not_mistaken_for_ipv6():
    assert "<ip>" not in normalize_message("Timeout at 10:00:01")
    assert normalize_message("Timeout at 10:00:01") == "Timeout at <n>:<n>:<n>"
