"""Read and update operations behind the incident, analysis and dashboard endpoints (Phase 6).

Validation, pagination metadata and the camelCase response shapes live here. SQL is in repositories/.
Usernames may appear in evidence: this is a local tool. They are excluded only from AI payloads.
"""
import json
import logging
import math
from contextlib import contextmanager
from typing import Iterator, List, Optional, Tuple

import psycopg

from backend.app.db import connect
from backend.app.errors import ApiError
from backend.app.repositories import analyses_repo, incidents_repo, stats_repo
from backend.app.services.severity import SEVERITY_LEVELS

logger = logging.getLogger("cyberguard.query")

INCIDENT_STATUSES = ("Open", "Investigating", "Resolved")
DASHBOARD_RECENT_ANALYSES = 5


# --- Validation (400 VALIDATION_ERROR with the field named, same style as the original API) ---

def validation_error(field: str, message: str) -> ApiError:
    return ApiError(400, "VALIDATION_ERROR",
                    "The request contains invalid or missing fields.",
                    [{"field": field, "message": message}])


def check_choice(field: str, value: Optional[str], allowed: Tuple[str, ...]) -> None:
    if value is not None and value not in allowed:
        raise validation_error(field, f"{field} must be one of: {', '.join(allowed)}.")


# --- Helpers ---

@contextmanager
def _database(database_url: str) -> Iterator[psycopg.Connection]:
    """Open a connection. Database errors become 503, never a stack trace."""
    try:
        with connect(database_url) as connection:
            yield connection
    except psycopg.Error as error:
        logger.error("Database query failed (%s)", type(error).__name__)
        raise ApiError(503, "DATABASE_UNAVAILABLE",
                       "The database is unavailable. Try again later.") from None


def pagination_meta(total: int, page: int, limit: int) -> dict:
    return {"total": total, "page": page, "limit": limit,
            "totalPages": math.ceil(total / limit) if total else 0}


def _iso(value) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _incident_json(row: dict) -> dict:
    return {
        "id": row["id"],
        "analysisId": row["analysis_id"],
        "incidentType": row["incident_type"],
        "severity": row["severity"],
        "status": row["status"],
        "title": row["title"],
        "sourceIp": row["source_ip"],
        "endpoint": row["endpoint"],
        "component": row["component"],
        "normalizedMessage": row["normalized_message"],
        # peakCount drives severity: the most occurrences in any single window of the burst.
        "peakCount": row["peak_count"],
        # evidenceCount is every event that belongs to the burst (rows in incident_events).
        "evidenceCount": row["evidence_count"],
        "windowStart": _iso(row["window_start"]),
        "windowEnd": _iso(row["window_end"]),
        "createdAt": _iso(row["created_at"]),
        "updatedAt": _iso(row["updated_at"]),
        "statusChangedBy": row.get("status_changed_by"),  # username, or None (D-16 audit)
    }


def _evidence_json(row: dict) -> dict:
    return {
        "id": row["id"],
        "lineNumber": row["line_number"],
        "occurredAt": _iso(row["occurred_at"]),
        "logLevel": row["log_level"],
        "eventType": row["event_type"],
        "outcome": row["outcome"],
        "username": row["username"],
        "sourceIp": row["source_ip"],
        "endpoint": row["endpoint"],
        "httpMethod": row["http_method"],
        "httpStatus": row["http_status"],
        "component": row["component"],
        "message": row["message"],
        "isSuspicious": row["is_suspicious"],
    }


def _analysis_json(row: dict, incident_counts: dict, suspicious: int) -> dict:
    counts = {severity: int(incident_counts.get(severity, 0)) for severity in SEVERITY_LEVELS}
    return {
        "id": row["id"],
        "originalFilename": row["original_filename"],
        "sizeBytes": row["file_size_bytes"],
        "status": row["status"],
        "totalLines": row["total_lines"],
        "parsedEvents": row["event_count"],
        "skippedLines": row["skipped_lines"],
        "suspiciousEvents": suspicious,
        "incidentCount": sum(counts.values()),
        "incidentCounts": counts,
        "createdAt": _iso(row["created_at"]),
        "completedAt": _iso(row["completed_at"]),
        "uploadedBy": row.get("uploaded_by"),  # username, or None (D-16 audit)
    }


def _analyses_json(connection, rows: List[dict]) -> List[dict]:
    """Attach per-severity incident counts and suspicious counts, from two GROUP BY queries."""
    ids = [row["id"] for row in rows]
    by_severity = analyses_repo.incident_counts_by_severity(connection, ids)
    suspicious = analyses_repo.suspicious_counts(connection, ids)
    return [_analysis_json(row, by_severity.get(row["id"], {}), suspicious.get(row["id"], 0))
            for row in rows]


def _not_found(what: str, identifier: int) -> ApiError:
    return ApiError(404, "NOT_FOUND", f"{what} {identifier} was not found.")


# --- Incidents ---

def list_incidents(database_url: str, *, severity: Optional[str], status: Optional[str],
                   analysis_id: Optional[int], page: int, limit: int) -> Tuple[List[dict], dict]:
    check_choice("severity", severity, SEVERITY_LEVELS)
    check_choice("status", status, INCIDENT_STATUSES)
    with _database(database_url) as connection:
        rows, total = incidents_repo.list_incidents(
            connection, severity=severity, status=status, analysis_id=analysis_id,
            limit=limit, offset=(page - 1) * limit,
        )
    return [_incident_json(row) for row in rows], pagination_meta(total, page, limit)


def incident_detail(database_url: str, incident_id: int, *, evidence_page: int,
                    evidence_limit: int) -> dict:
    with _database(database_url) as connection:
        row = incidents_repo.get_incident(connection, incident_id)
        if row is None:
            raise _not_found("Incident", incident_id)
        evidence = incidents_repo.list_evidence(
            connection, incident_id, limit=evidence_limit,
            offset=(evidence_page - 1) * evidence_limit,
        )

    data = _incident_json(row)
    data["summary"] = json.loads(row["evidence"])
    data["evidence"] = [_evidence_json(item) for item in evidence]
    data["evidencePagination"] = pagination_meta(row["evidence_count"], evidence_page, evidence_limit)
    return data


def update_incident_status(database_url: str, incident_id: int, status: str,
                           changed_by: Optional[int] = None) -> dict:
    check_choice("status", status, INCIDENT_STATUSES)
    if status is None:
        raise validation_error("status", "status is required.")
    with _database(database_url) as connection:
        if not incidents_repo.update_status(connection, incident_id, status, changed_by):
            raise _not_found("Incident", incident_id)
        row = incidents_repo.get_incident(connection, incident_id)
    return _incident_json(row)


# --- Analyses ---

def list_analyses(database_url: str, *, page: int, limit: int) -> Tuple[List[dict], dict]:
    with _database(database_url) as connection:
        rows, total = analyses_repo.list_analyses(connection, limit=limit, offset=(page - 1) * limit)
        items = _analyses_json(connection, rows)
    return items, pagination_meta(total, page, limit)


def analysis_detail(database_url: str, analysis_id: int, *, page: int, limit: int) -> dict:
    with _database(database_url) as connection:
        row = analyses_repo.get_analysis(connection, analysis_id)
        if row is None:
            raise _not_found("Analysis", analysis_id)
        summary = _analyses_json(connection, [row])[0]
        incidents, total = incidents_repo.list_incidents(
            connection, severity=None, status=None, analysis_id=analysis_id,
            limit=limit, offset=(page - 1) * limit,
        )
    return {
        "analysis": summary,
        "incidents": [_incident_json(item) for item in incidents],
        "incidentPagination": pagination_meta(total, page, limit),
    }


# --- Dashboard ---

def dashboard_stats(database_url: str, analysis_id: Optional[int]) -> dict:
    with _database(database_url) as connection:
        if analysis_id is not None and analyses_repo.get_analysis(connection, analysis_id) is None:
            raise _not_found("Analysis", analysis_id)

        totals = stats_repo.totals(connection, analysis_id)
        by_severity = stats_repo.incidents_by_severity(connection, analysis_id)
        by_status = stats_repo.incidents_by_status(connection, analysis_id)

        if analysis_id is None:
            recent_rows, _ = analyses_repo.list_analyses(
                connection, limit=DASHBOARD_RECENT_ANALYSES, offset=0)
        else:
            recent_rows = [analyses_repo.get_analysis(connection, analysis_id)]
        recent = _analyses_json(connection, recent_rows)

    return {
        "totalParsedEvents": totals["parsedEvents"],
        "suspiciousEvents": totals["suspiciousEvents"],
        "incidentsBySeverity": {s: by_severity.get(s, 0) for s in SEVERITY_LEVELS},
        "incidentsByStatus": {s: by_status.get(s, 0) for s in INCIDENT_STATUSES},
        "recentAnalyses": [
            {"id": a["id"], "originalFilename": a["originalFilename"], "status": a["status"],
             "createdAt": a["createdAt"], "parsedEvents": a["parsedEvents"],
             "incidentCount": a["incidentCount"]}
            for a in recent
        ],
    }
