"""Severity bands from occurrence counts (FR-09a).

    5-9 Low, 10-19 Medium, 20-49 High, 50 or more Critical.

Critical for the success-after-failures rule (FR-09b) is set by that rule itself, not here.
"""

SEVERITY_LEVELS = ("Low", "Medium", "High", "Critical")
MIN_INCIDENT_COUNT = 5


def severity_for_count(count: int) -> str:
    """Return the FR-09a severity for an occurrence count of at least 5."""
    if count >= 50:
        return "Critical"
    if count >= 20:
        return "High"
    if count >= 10:
        return "Medium"
    if count >= MIN_INCIDENT_COUNT:
        return "Low"
    raise ValueError(f"An incident needs at least {MIN_INCIDENT_COUNT} occurrences, got {count}.")
