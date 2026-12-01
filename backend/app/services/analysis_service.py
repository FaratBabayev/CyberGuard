"""Parses one validated upload and saves the analysis and its events in one transaction.

If any step fails, nothing is stored (FR-03 to FR-05, FR-16).
"""
import logging
from pathlib import Path

import psycopg

from backend.app.db import connect
from backend.app.errors import ApiError
from backend.app.repositories import analyses_repo, events_repo
from backend.app.services.parser import ParseSummary, parse_file

logger = logging.getLogger("cyberguard.analysis")


def save_parsed_upload(temp_path: Path, original_name: str, size_bytes: int, *,
                       database_url: str, upload_year: int) -> dict:
    """Parse the temporary file and store the results. Called by upload_service."""
    summary = parse_file(temp_path, upload_year)
    if not summary.events:
        raise ApiError(
            422, "NO_RECOGNIZABLE_EVENTS",
            "No line in the file matches a supported log format (authentication, "
            "application error or web access log). Nothing was saved.",
        )

    analysis_id = _save(database_url, original_name, size_bytes, summary)

    logger.info("Analysis %s saved: %d events, %d skipped lines",
                analysis_id, len(summary.events), summary.skipped_lines)

    return {
        "analysisId": analysis_id,
        "status": "completed",
        "originalFilename": original_name,
        "sizeBytes": size_bytes,
        "totalLines": summary.total_lines,
        "parsedEvents": len(summary.events),
        "skippedLines": summary.skipped_lines,
        "skippedLineNumbers": summary.skipped_line_numbers,
    }


def _save(database_url: str, original_name: str, size_bytes: int, summary: ParseSummary) -> int:
    """Store the analysis row and all parsed events in one transaction. Returns the analysis ID."""
    try:
        with connect(database_url) as connection:
            analysis_id = analyses_repo.insert_analysis(
                connection,
                original_filename=original_name,
                file_size_bytes=size_bytes,
                total_lines=summary.total_lines,
                skipped_lines=summary.skipped_lines,
                event_count=len(summary.events),
            )
            events_repo.insert_events(connection, analysis_id, summary.events)
            return analysis_id
    except psycopg.Error as error:
        logger.error("Could not save analysis (%s)", type(error).__name__)
        raise ApiError(
            503, "DATABASE_UNAVAILABLE",
            "The analysis could not be saved because the database is unavailable. Nothing was stored.",
        ) from None
