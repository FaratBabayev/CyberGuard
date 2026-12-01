"""Reads an uploaded log file line by line and collects the recognized events (FR-03, FR-04).

The file is read as a stream, so a large upload is never held in memory as one string.
"""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Tuple

from backend.app.services.log_formats import ParsedEvent, parse_line

MAX_REPORTED_SKIPPED_LINES = 10


@dataclass
class ParseSummary:
    total_lines: int = 0
    skipped_lines: int = 0
    # Line numbers only (never line content), at most the first 10.
    skipped_line_numbers: List[int] = field(default_factory=list)
    # (line_number, event) pairs for every recognized line.
    events: List[Tuple[int, ParsedEvent]] = field(default_factory=list)


def parse_lines(lines: Iterable[str], upload_year: int) -> ParseSummary:
    summary = ParseSummary()
    for line_number, raw_line in enumerate(lines, start=1):
        summary.total_lines += 1
        line = raw_line.rstrip("\r\n")
        if not line.strip():
            continue  # blank or whitespace-only: counted in totalLines, never skipped
        event = parse_line(line, upload_year)
        if event is None:
            summary.skipped_lines += 1
            if len(summary.skipped_line_numbers) < MAX_REPORTED_SKIPPED_LINES:
                summary.skipped_line_numbers.append(line_number)
        else:
            summary.events.append((line_number, event))
    return summary


def parse_file(path: Path, upload_year: int) -> ParseSummary:
    """Parse a validated (UTF-8, BOM allowed) upload from disk."""
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        return parse_lines(handle, upload_year)
