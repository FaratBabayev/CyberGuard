"""Rule-based texts shown when Gemini fails or its answer breaks the output rules (FR-21).

They are built only from the sanitized payload (FR-20) and must pass the same validator as a
Gemini answer (tested for every incident type and severity). If a text with the endpoint or
component would fail a privacy rule, a shorter text without them is used.
"""
import re
from typing import Dict, Iterable, List

from backend.app.ai import validation

_UNSAFE_CHARS = re.compile(r"[#`|*\r\n]")

INCIDENT_TEXT = {
    "FAILED_LOGIN_BURST": {
        "why": "{count} failed logins came from {ip} within {duration}. Many failures from one source in "
               "a short time usually mean someone is guessing passwords.",
        "risks": "An attacker may find a weak password and take over an account. The burst can also lock "
                 "out real users.",
        "steps": ["Check whether {ip} belongs to a known office, user or security scanner.",
                  "Review the targeted accounts for a successful login after the burst.",
                  "Block or rate-limit the source if it is not trusted, and enable account lockout."],
    },
    "LOGIN_SUCCESS_AFTER_FAILURES": {
        "why": "A login succeeded from {ip} right after {count} failed attempts from the same source. "
               "A success after many failures often means a guessed password.",
        "risks": "The account may now be controlled by an attacker, who could read data or move to "
                 "other systems.",
        "steps": ["Contact the account owner and confirm whether this login was theirs.",
                  "If not, reset the password, end the account's sessions and enable multi-factor sign-in.",
                  "Check what the account did after the login and block {ip} if it is not trusted."],
    },
    "REPEATED_APP_ERROR": {
        "why": "The same application error happened {count} times within {duration}{where}. Repeated "
               "identical errors point to a fault or to someone sending crafted input.",
        "risks": "Users may be unable to finish their work, and an attacker may be probing the "
                 "application for a weakness.",
        "steps": ["Read the error message and find the code that raises it.",
                  "Check whether the errors come from one source or from many users.",
                  "Fix the fault or add input validation, then watch whether the errors stop."],
    },
    "REPEATED_SERVER_ERROR": {
        "why": "The server answered with HTTP 5xx errors {count} times within {duration}{where}. "
               "Many server errors on one endpoint mean it is failing.",
        "risks": "The feature behind this endpoint is down for users, and the errors may expose "
                 "internal details or come from an attack.",
        "steps": ["Open the backend logs for this endpoint at the incident time.",
                  "Check whether the database or another dependency was down.",
                  "Fix or roll back the failing change and confirm the endpoint answers normally."],
    },
}
GENERIC_TEXT = {
    "why": "A detection rule found {count} matching events within {duration}.",
    "risks": "The events may show an attack or a fault that needs attention.",
    "steps": ["Review the evidence events listed on this page.",
              "Decide whether the activity is expected and change the status."],
}


def _safe(text) -> str:
    return _UNSAFE_CHARS.sub("", str(text)).strip()[:80]


def _duration(seconds) -> str:
    if not isinstance(seconds, int) or seconds <= 0:
        return "a short time"
    if seconds < 120:
        return f"{seconds} seconds"
    return f"{round(seconds / 60)} minutes"


def _explanation_text(payload: dict, with_place: bool) -> str:
    template = INCIDENT_TEXT.get(payload.get("incidentType"), GENERIC_TEXT)
    where = ""
    if with_place and payload.get("endpoint"):
        where = f" on endpoint {_safe(payload['endpoint'])}"
    elif with_place and payload.get("component"):
        where = f" in component {_safe(payload['component'])}"
    values = {
        "count": payload.get("peakCountInOneWindow", "several"),
        "ip": payload.get("sourceIpMasked") or "the source address",
        "duration": _duration(payload.get("durationSeconds")),
        "where": where,
    }
    steps = "\n".join(f"{number}. {step.format(**values)}"
                      for number, step in enumerate(template["steps"], start=1))
    severity = payload.get("severity", "unknown")
    return (f"Why this may be suspicious:\n{template['why'].format(**values)} "
            f"The detection rule rated it {severity} severity.\n"
            f"Possible risks:\n{template['risks']}\n"
            f"Investigation steps:\n{steps}")


def explanation(payload: dict, usernames: Iterable[str] = ()) -> str:
    """A valid explanation for this incident without AI."""
    usernames = list(usernames)
    text = _explanation_text(payload, with_place=True)
    if validation.explanation_problems(text, payload.get("severity"), usernames):
        text = _explanation_text(payload, with_place=False)
    return text


_TYPE_NAMES = {
    "FAILED_LOGIN_BURST": "failed login burst",
    "LOGIN_SUCCESS_AFTER_FAILURES": "login success after failures",
    "REPEATED_APP_ERROR": "repeated application error",
    "REPEATED_SERVER_ERROR": "repeated HTTP 5xx errors",
}


def summary(counts: Dict[str, int], incident_payloads: List[dict], usernames: Iterable[str] = ()) -> str:
    """A valid summary without AI: the counts line, then the three most severe incidents."""
    usernames = list(usernames)
    head = validation.counts_line(counts)
    total = sum(counts.values())
    if total == 0:
        return head + "\nNo incidents were detected in this file."
    order = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
    top = sorted(incident_payloads, key=lambda item: (order.get(item.get("severity"), 9),
                                                      -item.get("peakCountInOneWindow", 0)))[:3]
    lines = [head, f"{total} incident(s) were detected. The most severe:"]
    for number, item in enumerate(top, start=1):
        source = f" from {item['sourceIpMasked']}" if item.get("sourceIpMasked") else ""
        lines.append(f"{number}. {item.get('severity')} {_TYPE_NAMES.get(item.get('incidentType'), 'incident')}"
                     f"{source}, {item.get('peakCountInOneWindow', '?')} events in one window.")
    lines.append("Open each incident for its evidence and next steps.")
    text = "\n".join(lines)
    if validation.summary_problems(text, counts, usernames):
        text = head + "\nOpen the incident list for the details of each incident."
    return text
