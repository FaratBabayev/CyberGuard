"""Temporary storage for uploads (FR-16).

The upload is written to uploads/tmp under a random name. The user's filename is never used as a
path. The temporary file is always deleted in a finally block, on success and on every error.
"""
import logging
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from fastapi import UploadFile
from starlette.concurrency import run_in_threadpool

from backend.app.services.upload_validator import (
    TextChecker,
    check_extension,
    check_size,
    empty_file_error,
    sanitize_filename,
)

logger = logging.getLogger("cyberguard.upload")

CHUNK_SIZE = 64 * 1024


@dataclass(frozen=True)
class UploadLimits:
    max_bytes: int
    max_mb: int
    upload_dir: Path


# Called with (temp_path, sanitized_original_name, size_in_bytes) once the file is valid.
# Phase 4 passes the parser here. The temp file exists only while this runs.
ProcessSavedFile = Callable[[Path, str, int], Any]


async def handle_upload(file: UploadFile, limits: UploadLimits,
                        process_saved_file: ProcessSavedFile) -> Any:
    """Check, store, process and delete one upload. Returns what process_saved_file returns."""
    original_name = sanitize_filename(file.filename)
    check_extension(original_name)  # reject the type before reading any content

    temp_path = new_temp_path(limits.upload_dir)
    try:
        size_bytes = await save_validated_copy(file, temp_path, limits)
        # Parsing and database work are blocking, so they run in a worker thread.
        return await run_in_threadpool(process_saved_file, temp_path, original_name, size_bytes)
    finally:
        delete_temp_file(temp_path)


def new_temp_path(upload_dir: Path) -> Path:
    """Return a new random path inside the upload folder. The user's name is not used."""
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir / f"{uuid.uuid4().hex}.tmp"


async def save_validated_copy(file: UploadFile, temp_path: Path, limits: UploadLimits) -> int:
    """Copy the upload in chunks, checking size and text as it goes. Returns the size in bytes."""
    checker = TextChecker()
    total_bytes = 0
    with open(temp_path, "xb") as output:
        while True:
            chunk = await file.read(CHUNK_SIZE)
            if not chunk:
                break
            total_bytes += len(chunk)
            check_size(total_bytes, limits.max_bytes, limits.max_mb)
            checker.feed(chunk)
            output.write(chunk)

    if total_bytes == 0:
        raise empty_file_error()
    checker.finish()
    return total_bytes


def delete_temp_file(temp_path: Path) -> None:
    """Delete the temporary file if it exists. A failure is logged without the file name."""
    try:
        temp_path.unlink(missing_ok=True)
    except OSError as error:
        logger.error("Could not delete a temporary upload (%s)", type(error).__name__)
