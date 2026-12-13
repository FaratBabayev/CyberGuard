"""Parses one validated upload, runs detection, and saves everything in one transaction.

Order inside the transaction: analysis row, parsed events, incidents, evidence links,
suspicious flags. If any step fails, nothing is stored (FR-03 to FR-05, FR-07, FR-08, FR-16).
"""
import logging
from pathlib import Path
from typing import List, Optional, Tuple

import psycopg

from backend.app.db import connect
from backend.app.errors import ApiError
from backend.app.repositories import analyses_repo, events_repo, incidents_repo
from backend.app.services.detection_rules import Incident, detect_all
from backend.app.services.parser import ParseSummary, parse_file
from backend.app.services.severity import SEVERITY_LEVELS

logger = logging.getLogger("cyberguard.analysis")


def save_parsed_upload(temp_path: Path, original_name: str, size_bytes: int, *,
                       database_url: str, upload_year: int, created_by: Optional[int] = None) -> dict:
    """Parse the temporary file, run detection and store the results. Called by upload_service."""
    summary = parse_file(temp_path, upload_year)
    if not summary.events:
        raise ApiError(
            422, "NO_RECOGNIZABLE_EVENTS",
            "No line in the file matches a supported log format (authentication, "
            "application error or web access log). Nothing was saved.",
        )

    analysis_id, incidents, incident_ids, suspicious_count = _save(
        database_url, original_name, size_bytes, summary, created_by
    )
    counts = {level: 0 for level in SEVERITY_LEVELS}
    for incident in incidents:
        counts[incident.severity] += 1
    critical_ids = [
        incident_id for incident_id, incident in zip(incident_ids, incidents)
        if incident.severity == "Critical"
    ]

    logger.info("Analysis %s saved: %d events, %d skipped lines, %d incidents, %d suspicious events",
                analysis_id, len(summary.events), summary.skipped_lines,
                len(incidents), suspicious_count)

    return {
        "analysisId": analysis_id,
        "status": "completed",
        "originalFilename": original_name,
        "sizeBytes": size_bytes,
        "totalLines": summary.total_lines,
        "parsedEvents": len(summary.events),
        "skippedLines": summary.skipped_lines,
        "skippedLineNumbers": summary.skipped_line_numbers,
        "suspiciousEvents": suspicious_count,
        "incidentCount": len(incidents),
        "incidentCounts": counts,
        "criticalIncidentIds": critical_ids,
    }


def _save(database_url: str, original_name: str, size_bytes: int,
          summary: ParseSummary, created_by: Optional[int] = None) -> Tuple[int, List[Incident], List[int], int]:
    """Store the analysis in one transaction. Returns (analysis ID, incidents, incident IDs, suspicious count)."""
    try:
        with connect(database_url) as connection:
            analysis_id = analyses_repo.insert_analysis(
                connection,
                original_filename=original_name,
                file_size_bytes=size_bytes,
                total_lines=summary.total_lines,
                skipped_lines=summary.skipped_lines,
                event_count=len(summary.events),
                created_by=created_by,
            )
            events_repo.insert_events(connection, analysis_id, summary.events)
            ids_by_line = events_repo.fetch_event_ids_by_line(connection, analysis_id)

            identified = [(ids_by_line[line], event) for line, event in summary.events]
            incidents = detect_all(identified)

            incident_ids = []
            for incident in incidents:
                incident_id = incidents_repo.insert_incident(connection, analysis_id, incident)
                incidents_repo.link_evidence(connection, incident_id, incident.evidence_event_ids)
                incident_ids.append(incident_id)

            suspicious = sorted({event_id for inc in incidents for event_id in inc.evidence_event_ids})
            events_repo.mark_suspicious(connection, suspicious)
            return analysis_id, incidents, incident_ids, len(suspicious)
    except psycopg.Error as error:
        logger.error("Could not save analysis (%s)", type(error).__name__)
        raise ApiError(
            503, "DATABASE_UNAVAILABLE",
            "The analysis could not be saved because the database is unavailable. Nothing was stored.",
        ) from None
