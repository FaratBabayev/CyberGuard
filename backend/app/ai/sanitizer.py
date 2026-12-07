"""Sanitized evidence payloads for Gemini (FR-20).

What is sent: the detection rule, counts, time window, severity, the masked source IP,
the normalized endpoint or error message, and simple counts (outcomes, HTTP status codes).
What is never sent: raw log lines, the uploaded file, usernames, full IP addresses,
the incident title (it contains the full IP) and the file name.

As a last check, check_payload() refuses a payload that still contains a username of
that analysis or a full IP address. The caller then reports "AI unavailable" instead
of sending anything (fail closed).
"""
import ipaddress
import json
import re
from typing import Dict, Iterable, List, Optional

RULE_DESCRIPTIONS = {
    "FAILED_LOGIN_BURST": "FR-06a: 5 or more failed logins from the same source IP within 2 minutes",
    "LOGIN_SUCCESS_AFTER_FAILURES": "FR-06d: a successful login from an IP that had 5 or more failed "
                                    "logins in the 2 minutes before it",
    "REPEATED_APP_ERROR": "FR-06b: the same application error 5 or more times within 5 minutes",
    "REPEATED_SERVER_ERROR": "FR-06c: 5 or more HTTP 5xx responses for the same endpoint within 5 minutes",
}
MAX_INCIDENTS_IN_SUMMARY = 10
_SEVERITY_ORDER = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}

_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_IPV6_CANDIDATE = re.compile(r"(?<![0-9A-Za-z:])[0-9A-Fa-f:]{2,}(?![0-9A-Za-z:])")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
MIN_USERNAME_LENGTH = 2  # one-letter "usernames" would mask ordinary words


class UnsafePayload(Exception):
    """The payload still contains something that must not leave the machine."""


def mask_ip(ip: Optional[str]) -> Optional[str]:
    """198.51.100.23 -> 198.51.x.x ; 2001:db8::1 -> 2001:db8:x:x:x:x:x:x ; anything else -> None."""
    if not ip:
        return None
    try:
        address = ipaddress.ip_address(ip.strip())
    except ValueError:
        return None
    if address.version == 4:
        first, second, _, _ = str(address).split(".")
        return f"{first}.{second}.x.x"
    groups = address.exploded.split(":")
    return ":".join(groups[:2] + ["x"] * 6)


def _username_pattern(usernames: Iterable[str]) -> Optional[re.Pattern]:
    names = sorted({name for name in usernames if name and len(name) >= MIN_USERNAME_LENGTH},
                   key=len, reverse=True)
    if not names:
        return None
    return re.compile(r"(?<!\w)(?:" + "|".join(re.escape(name) for name in names) + r")(?!\w)",
                      re.IGNORECASE)


def _mask_ipv6_text(match: "re.Match[str]") -> str:
    text = match.group(0)
    if text.count(":") < 2:
        return text  # times like 10:00 are not addresses
    return mask_ip(text) or text


def scrub_text(text: Optional[str], usernames: Iterable[str] = ()) -> Optional[str]:
    """Remove usernames, e-mail addresses and full IP addresses from free text."""
    if text is None:
        return None
    text = _EMAIL.sub("<email>", text)
    text = _IPV4.sub(lambda match: mask_ip(match.group(0)) or "<ip>", text)
    text = _IPV6_CANDIDATE.sub(_mask_ipv6_text, text)
    pattern = _username_pattern(usernames)
    if pattern is not None:
        text = pattern.sub("<user>", text)
    return text


def incident_payload(incident: dict, evidence_counts: Dict[str, Dict[str, int]],
                     usernames: Iterable[str]) -> dict:
    """Payload for one incident.

    incident: the database row. evidence_counts: {"outcomes": {...}, "httpStatuses": {...},
    "httpMethods": {...}} counted in SQL over the evidence events (see ai_repo.evidence_counts).
    """
    usernames = list(usernames)
    window_start, window_end = incident.get("window_start"), incident.get("window_end")
    payload = {
        "incidentType": incident["incident_type"],
        "detectionRule": RULE_DESCRIPTIONS.get(incident["incident_type"], incident["incident_type"]),
        "severity": incident["severity"],
        "peakCountInOneWindow": incident["peak_count"],
        "eventsInBurst": incident.get("evidence_count"),
        "windowStart": window_start.isoformat() if window_start else None,
        "windowEnd": window_end.isoformat() if window_end else None,
        "durationSeconds": int((window_end - window_start).total_seconds())
        if window_start and window_end else None,
        "sourceIpMasked": mask_ip(incident.get("source_ip")),
        "endpoint": scrub_text(incident.get("endpoint"), usernames),
        "component": scrub_text(incident.get("component"), usernames),
        "normalizedErrorMessage": scrub_text(incident.get("normalized_message"), usernames),
    }
    # Only fixed words and numbers here (success/failure, 503, GET), never free text.
    payload["outcomeCounts"] = evidence_counts.get("outcomes") or None
    payload["httpStatusCounts"] = evidence_counts.get("httpStatuses") or None
    payload["httpMethodCounts"] = evidence_counts.get("httpMethods") or None
    # Leave out empty fields so the prompt stays short.
    return {key: value for key, value in payload.items() if value not in (None, "", {})}


def analysis_payload(analysis: dict, incident_counts: Dict[str, int], suspicious_events: int,
                     incident_payloads: List[dict]) -> dict:
    """Payload for one analysis: counts plus the most severe incidents (already sanitized)."""
    ordered = sorted(incident_payloads,
                     key=lambda item: (_SEVERITY_ORDER.get(item["severity"], 9),
                                       -item.get("peakCountInOneWindow", 0)))
    return {
        "totalLines": analysis["total_lines"],
        "parsedEvents": analysis["event_count"],
        "skippedLines": analysis["skipped_lines"],
        "suspiciousEvents": suspicious_events,
        "incidentCountsBySeverity": incident_counts,
        "totalIncidents": sum(incident_counts.values()),
        "incidents": ordered[:MAX_INCIDENTS_IN_SUMMARY],
        "incidentsNotListed": max(0, len(ordered) - MAX_INCIDENTS_IN_SUMMARY),
    }


def check_payload(payload: dict, usernames: Iterable[str]) -> str:
    """Return the payload as JSON text, or raise UnsafePayload if anything private is left."""
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    pattern = _username_pattern(usernames)
    if pattern is not None and pattern.search(text):
        raise UnsafePayload("a username is still in the AI payload")
    if _IPV4.search(text):
        raise UnsafePayload("a full IPv4 address is still in the AI payload")
    for match in _IPV6_CANDIDATE.finditer(text):
        if match.group(0).count(":") >= 2:
            try:
                ipaddress.IPv6Address(match.group(0))
            except ValueError:
                continue
            raise UnsafePayload("a full IPv6 address is still in the AI payload")
    return text
