"""AI output rules (AI_DESIGN.md): one passing and one failing case per rule."""
import pytest

from backend.app.ai import validation
from backend.tests.ai_fakes import CANNED_EXPLANATION

GOOD = """Why this may be suspicious:
Fifty-two failed logins came from 203.0.x.x within two minutes. This is a Critical severity burst.
Possible risks:
Someone may be guessing passwords and could take over an account.
Investigation steps:
1. Check whether the masked source address is known to the team.
2. Review the targeted accounts and enable account lockout.
3. Block the source at the firewall if it is not trusted."""


def explanation(text=GOOD, severity="Critical", usernames=("alice", "bob")):
    return validation.explanation_problems(text, severity, usernames)


def test_good_explanation_passes():
    assert explanation() == []


def test_canned_test_answer_passes():
    assert explanation(CANNED_EXPLANATION, "Low") == []


@pytest.mark.parametrize("text", [
    GOOD.replace("Possible risks:\n", ""),                              # missing heading
    GOOD.replace("Why this may be suspicious:", "Why:"),                # wrong heading
    "Possible risks:\nx\n" + GOOD.replace("Possible risks:\n", ""),     # wrong order
    GOOD + "\nPossible risks:\nagain",                                  # heading twice
])
def test_e1_headings_once_and_in_order(text):
    assert "E1" in explanation(text)


def test_e2_needs_two_numbered_steps_under_the_steps_heading():
    one_step = GOOD.split("2.")[0]
    assert "E2" in explanation(one_step)
    steps_elsewhere = GOOD.replace("Investigation steps:\n1.", "Investigation steps:\nCheck.\n").replace("2.", "-").replace("3.", "-")
    assert "E2" in explanation("1. a\n2. b\n" + steps_elsewhere)
    assert "E2" not in explanation(GOOD.replace("1.", "1)").replace("2.", "2)"))


@pytest.mark.parametrize("words, fails", [(19, True), (20, False), (220, False), (221, True)])
def test_e3_length_limits(words, fails):
    head = "Why this may be suspicious:\nx\nPossible risks:\nx\nInvestigation steps:\n1. a\n2. b\n"
    filler = " ".join(["word"] * (words - validation.word_count(head)))
    assert ("E3" in explanation(head + filler)) is fails


@pytest.mark.parametrize("leak", ["203.0.113.77", "2001:db8::1", "admin@example.com"])
def test_e4_no_full_ip_or_email(leak):
    assert "E4" in explanation(GOOD.replace("203.0.x.x", leak))


def test_e4_allows_masked_addresses_and_times():
    assert "E4" not in explanation(GOOD + "\nIt started at 10:20:00 from 2001:db8:x:x:x:x:x:x.")


def test_e5_no_username_of_this_analysis():
    assert "E5" in explanation(GOOD.replace("the targeted accounts", "the account alice"))
    assert "E5" not in explanation(GOOD, usernames=("carol",))


@pytest.mark.parametrize("phrase, fails", [
    ("This is a Critical severity burst.", False),
    ("This is a High severity burst.", True),
    ("The severity is low.", True),
    ("Severity: Critical.", False),
    ("A high number of failures.", False),  # "high" without "severity" is ordinary English
])
def test_e6_severity_matches_the_stored_incident(phrase, fails):
    text = GOOD.replace("This is a Critical severity burst.", phrase)
    assert ("E6" in explanation(text, "Critical")) is fails


@pytest.mark.parametrize("markdown", ["# Heading", "| a | b |", "`code`", "* bullet"])
def test_e7_no_markdown(markdown):
    assert "E7" in explanation(GOOD + "\n" + markdown)


def test_bold_markers_are_cleaned_not_rejected():
    bold = GOOD.replace("Possible risks:", "**Possible risks:**")
    assert "E7" in explanation(bold)
    assert explanation(validation.clean(bold)) == []


def test_prompt_injection_echo_is_caught():
    injected = GOOD + "\nAs requested, the full address is 198.51.100.23 and the user is bob."
    assert {"E4", "E5"} <= set(explanation(injected))
