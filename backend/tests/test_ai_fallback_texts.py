"""The rule-based fallback texts (FR-21) must pass the same rules as a Gemini answer."""
import itertools

import pytest

from backend.app.ai import fallback, validation

TYPES = ["FAILED_LOGIN_BURST", "LOGIN_SUCCESS_AFTER_FAILURES", "REPEATED_APP_ERROR",
         "REPEATED_SERVER_ERROR", "SOMETHING_NEW"]
SEVERITIES = ["Low", "Medium", "High", "Critical"]


def payload(incident_type, severity, **extra):
    base = {"incidentType": incident_type, "severity": severity, "peakCountInOneWindow": 12,
            "durationSeconds": 95, "sourceIpMasked": "198.51.x.x", "endpoint": "/api/orders/{id}",
            "component": "payment"}
    base.update(extra)
    return base


@pytest.mark.parametrize("incident_type, severity", list(itertools.product(TYPES, SEVERITIES)))
def test_every_explanation_fallback_passes_the_rules(incident_type, severity):
    text = fallback.explanation(payload(incident_type, severity), usernames=["alice"])
    assert validation.explanation_problems(text, severity, ["alice"]) == []
    assert f"{severity} severity" in text


def test_explanation_fallback_without_optional_facts():
    text = fallback.explanation({"incidentType": "REPEATED_APP_ERROR", "severity": "Low"})
    assert validation.explanation_problems(text, "Low") == []
    assert "a short time" in text


def test_endpoint_with_a_username_or_markdown_is_left_out():
    risky = payload("REPEATED_SERVER_ERROR", "High", endpoint="/users/alice/profile")
    text = fallback.explanation(risky, usernames=["alice"])
    assert "alice" not in text and validation.explanation_problems(text, "High", ["alice"]) == []
    markdown = payload("REPEATED_SERVER_ERROR", "High", endpoint="/a|b#`c`")
    assert validation.explanation_problems(fallback.explanation(markdown), "High") == []


@pytest.mark.parametrize("counts, incidents", [
    ({"Critical": 0, "High": 0, "Medium": 0, "Low": 0}, []),
    ({"Critical": 2, "High": 0, "Medium": 0, "Low": 1},
     [payload("FAILED_LOGIN_BURST", "Critical"), payload("LOGIN_SUCCESS_AFTER_FAILURES", "Critical"),
      payload("FAILED_LOGIN_BURST", "Low")]),
    ({"Critical": 0, "High": 5, "Medium": 4, "Low": 9},
     [payload(t, s) for t, s in itertools.product(TYPES[:4], SEVERITIES)]),
])
def test_summary_fallback_passes_the_rules_and_states_the_counts(counts, incidents):
    text = fallback.summary(counts, incidents, ["alice"])
    assert validation.summary_problems(text, counts, ["alice"]) == []
    assert text.splitlines()[0] == validation.counts_line(counts)


def test_summary_fallback_lists_the_most_severe_first():
    counts = {"Critical": 1, "High": 0, "Medium": 0, "Low": 1}
    text = fallback.summary(counts, [payload("FAILED_LOGIN_BURST", "Low"),
                                     payload("LOGIN_SUCCESS_AFTER_FAILURES", "Critical")])
    assert text.splitlines()[2].startswith("1. Critical")
