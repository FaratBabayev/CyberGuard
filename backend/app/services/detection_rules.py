"""Detection rules FR-06a to FR-06d. Pure functions: events in, incidents out. No database access.

Input: a list of (event_id, ParsedEvent) pairs.
Output: a list of Incident objects. The caller saves them and marks the evidence events.

Window rules are described in burst_windows.py. In short: windows are inclusive, one burst is
one incident, and severity uses the largest count found in any single window of the burst.

Rules:
- FR-06a FAILED_LOGIN_BURST: 5+ failed logins from one source IP within 2 minutes.
- FR-06b REPEATED_APP_ERROR: 5+ occurrences of the same normalized error (same component) within 5 minutes.
- FR-06c REPEATED_SERVER_ERROR: 5+ HTTP 5xx responses on the same normalized endpoint within 5 minutes.
- FR-06d LOGIN_SUCCESS_AFTER_FAILURES: a successful login from an IP that had 5+ failed logins
  in the 2 minutes before it. Always Critical (FR-09b). Reported in addition to FR-06a.
"""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.app.services.burst_windows import find_bursts
from backend.app.services.log_formats import ParsedEvent
from backend.app.services.normalizer import known_usernames, normalize_endpoint, normalize_message
from backend.app.services.severity import severity_for_count

IdentifiedEvent = Tuple[int, ParsedEvent]

BURST_THRESHOLD = 5
LOGIN_WINDOW = timedelta(minutes=2)
FIVE_MINUTE_WINDOW = timedelta(minutes=5)

FAILED_LOGIN_BURST = "FAILED_LOGIN_BURST"
LOGIN_SUCCESS_AFTER_FAILURES = "LOGIN_SUCCESS_AFTER_FAILURES"
REPEATED_APP_ERROR = "REPEATED_APP_ERROR"
REPEATED_SERVER_ERROR = "REPEATED_SERVER_ERROR"


@dataclass(frozen=True)
class Incident:
    incident_type: str
    severity: str
    title: str
    window_start: datetime
    window_end: datetime
    event_count: int                       # peak occurrences in one window (drives severity)
    evidence_event_ids: Tuple[int, ...]    # every event in the burst, sorted
    source_ip: Optional[str] = None
    endpoint: Optional[str] = None
    component: Optional[str] = None
    normalized_message: Optional[str] = None
    summary: Dict[str, Any] = field(default_factory=dict)  # structured, no usernames


def detect_all(events: Sequence[IdentifiedEvent]) -> List[Incident]:
    """Run every rule and return the incidents, ordered by start time."""
    incidents = (
        detect_failed_login_bursts(events)
        + detect_success_after_failures(events)
        + detect_repeated_app_errors(events)
        + detect_repeated_server_errors(events)
    )
    return sorted(incidents, key=lambda inc: (inc.window_start, inc.incident_type))


def detect_failed_login_bursts(events: Sequence[IdentifiedEvent]) -> List[Incident]:
    """FR-06a: 5+ failed logins from the same source IP within 2 minutes."""
    by_ip: Dict[str, list] = defaultdict(list)
    for event_id, event in events:
        if event.event_type == "login_failure" and event.source_ip and event.occurred_at:
            by_ip[event.source_ip].append((event.occurred_at, event_id))

    incidents = []
    for ip, entries in by_ip.items():
        for burst in find_bursts(entries, LOGIN_WINDOW, BURST_THRESHOLD):
            incidents.append(Incident(
                incident_type=FAILED_LOGIN_BURST,
                severity=severity_for_count(burst.peak_count),
                title=f"Failed login burst from {ip}",
                window_start=burst.start,
                window_end=burst.end,
                event_count=burst.peak_count,
                evidence_event_ids=tuple(sorted(burst.payloads)),
                source_ip=ip,
                summary={"rule": "FR-06a", "count": burst.peak_count,
                         "windowSeconds": 120, "sourceIp": ip},
            ))
    return incidents


def detect_success_after_failures(events: Sequence[IdentifiedEvent]) -> List[Incident]:
    """FR-06d: a successful login from an IP with 5+ failed logins in the 2 minutes before it.

    Successes from the same IP whose windows overlap (within 2 minutes of each other) are
    merged into one incident.
    """
    failures: Dict[str, list] = defaultdict(list)
    successes: Dict[str, list] = defaultdict(list)
    for event_id, event in events:
        if not (event.source_ip and event.occurred_at):
            continue
        if event.event_type == "login_failure":
            failures[event.source_ip].append((event.occurred_at, event_id))
        elif event.event_type == "login_success":
            successes[event.source_ip].append((event.occurred_at, event_id))

    incidents = []
    for ip, success_list in successes.items():
        if len(failures.get(ip, [])) < BURST_THRESHOLD:
            continue
        failure_list = sorted(failures[ip])
        failure_times = [time for time, _ in failure_list]

        groups: List[dict] = []
        for success_time, success_id in sorted(success_list):
            low = bisect_left(failure_times, success_time - LOGIN_WINDOW)
            high = bisect_right(failure_times, success_time)
            window_failures = failure_list[low:high]
            if len(window_failures) < BURST_THRESHOLD:
                continue
            if groups and success_time - groups[-1]["last_success"] <= LOGIN_WINDOW:
                group = groups[-1]
                group["failure_ids"].update(event_id for _, event_id in window_failures)
                group["success_ids"].append(success_id)
                group["last_success"] = success_time
                group["peak"] = max(group["peak"], len(window_failures))
            else:
                groups.append({
                    "first_failure": window_failures[0][0],
                    "last_success": success_time,
                    "failure_ids": {event_id for _, event_id in window_failures},
                    "success_ids": [success_id],
                    "peak": len(window_failures),
                })

        for group in groups:
            evidence = tuple(sorted(group["failure_ids"] | set(group["success_ids"])))
            incidents.append(Incident(
                incident_type=LOGIN_SUCCESS_AFTER_FAILURES,
                severity="Critical",  # FR-09b
                title=f"Successful login after failures from {ip}",
                window_start=group["first_failure"],
                window_end=group["last_success"],
                event_count=group["peak"],
                evidence_event_ids=evidence,
                source_ip=ip,
                summary={"rule": "FR-06d", "failures": group["peak"], "windowSeconds": 120,
                         "sourceIp": ip, "successEvents": len(group["success_ids"])},
            ))
    return incidents


def detect_repeated_app_errors(events: Sequence[IdentifiedEvent]) -> List[Incident]:
    """FR-06b: 5+ occurrences of the same normalized error in one component within 5 minutes."""
    # Every username seen anywhere in this analysis is masked in error messages (FR-20 groundwork).
    usernames = known_usernames(event.username for _, event in events)
    groups: Dict[Tuple[str, str], list] = defaultdict(list)
    for event_id, event in events:
        if event.event_type == "app_error" and event.occurred_at and event.component:
            key = (event.component, normalize_message(event.message or "", usernames))
            groups[key].append((event.occurred_at, event_id))

    incidents = []
    for (component, normalized), entries in groups.items():
        for burst in find_bursts(entries, FIVE_MINUTE_WINDOW, BURST_THRESHOLD):
            incidents.append(Incident(
                incident_type=REPEATED_APP_ERROR,
                severity=severity_for_count(burst.peak_count),
                title=f"Repeated application error in {component}",
                window_start=burst.start,
                window_end=burst.end,
                event_count=burst.peak_count,
                evidence_event_ids=tuple(sorted(burst.payloads)),
                component=component,
                normalized_message=normalized,
                summary={"rule": "FR-06b", "count": burst.peak_count, "windowSeconds": 300,
                         "component": component, "normalizedMessage": normalized},
            ))
    return incidents


def detect_repeated_server_errors(events: Sequence[IdentifiedEvent]) -> List[Incident]:
    """FR-06c: 5+ HTTP 5xx responses on the same normalized endpoint within 5 minutes."""
    groups: Dict[str, list] = defaultdict(list)
    for event_id, event in events:
        if (event.http_status is not None and 500 <= event.http_status <= 599
                and event.endpoint and event.occurred_at):
            groups[normalize_endpoint(event.endpoint)].append((event.occurred_at, event_id))

    incidents = []
    for endpoint, entries in groups.items():
        for burst in find_bursts(entries, FIVE_MINUTE_WINDOW, BURST_THRESHOLD):
            incidents.append(Incident(
                incident_type=REPEATED_SERVER_ERROR,
                severity=severity_for_count(burst.peak_count),
                title=f"Repeated HTTP 5xx errors on {endpoint}",
                window_start=burst.start,
                window_end=burst.end,
                event_count=burst.peak_count,
                evidence_event_ids=tuple(sorted(burst.payloads)),
                endpoint=endpoint,
                summary={"rule": "FR-06c", "count": burst.peak_count, "windowSeconds": 300,
                         "endpoint": endpoint},
            ))
    return incidents
