"""Checks on an uploaded file before it is parsed: type, size, text content (FR-02a, FR-02b, D-13).

Each check raises ApiError with a message that names the reason.
"""
import codecs
import os
import re
from typing import Optional

from backend.app.errors import ApiError

ALLOWED_EXTENSIONS = (".log", ".txt")
MAX_FILENAME_LENGTH = 100
MAX_EXTENSION_LENGTH = 20
MULTIPART_OVERHEAD_BYTES = 64 * 1024  # room for multipart headers around the file
_UNSAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9._ -]")


def sanitize_filename(raw_name: Optional[str]) -> str:
    """Return a safe display name: no folders, no unusual characters, short.

    "../../evil.log" becomes "evil.log". This name is metadata only. It is never used as a path.
    """
    name = (raw_name or "").replace("\\", "/").split("/")[-1]
    name = _UNSAFE_FILENAME_CHARS.sub("_", name).strip(" .")
    if not name:
        return "upload"
    if len(name) > MAX_FILENAME_LENGTH:
        stem, extension = os.path.splitext(name)
        extension = extension[:MAX_EXTENSION_LENGTH]
        name = stem[: max(0, MAX_FILENAME_LENGTH - len(extension))] + extension
    return name


def check_extension(filename: str) -> None:
    """Accept only .log and .txt, in any letter case (FR-02a). Takes a sanitized name."""
    _, extension = os.path.splitext(filename)
    extension = extension.lower()
    if not extension:
        raise ApiError(
            415, "UNSUPPORTED_FILE_TYPE",
            "The file has no extension. Only .log and .txt files are accepted.",
        )
    if extension not in ALLOWED_EXTENSIONS:
        raise ApiError(
            415, "UNSUPPORTED_FILE_TYPE",
            f"The file type '{extension}' is not supported. Only .log and .txt files are accepted.",
        )


def file_too_large_error(max_mb: int) -> ApiError:
    return ApiError(
        413, "FILE_TOO_LARGE",
        f"The file is larger than {max_mb} MB. Upload a file of {max_mb} MB or less.",
    )


def check_size(total_bytes: int, max_bytes: int, max_mb: int) -> None:
    """Called with the running total while the upload is read, never with the Content-Length header."""
    if total_bytes > max_bytes:
        raise file_too_large_error(max_mb)


def check_declared_length(content_length: Optional[str], max_bytes: int, max_mb: int) -> None:
    """Early rejection from the Content-Length header, before the body is read.

    The header is only a hint, so it is checked against the limit plus a margin for
    multipart overhead. Byte counting in save_validated_copy remains the real check.
    A missing or non-numeric header is ignored here.
    """
    if content_length is None or not content_length.strip().isdigit():
        return
    if int(content_length) > max_bytes + MULTIPART_OVERHEAD_BYTES:
        raise file_too_large_error(max_mb)


def empty_file_error() -> ApiError:
    return ApiError(400, "EMPTY_FILE", "The file is empty. Upload a log file with at least one line.")


def not_text_error() -> ApiError:
    return ApiError(
        400, "NOT_TEXT_FILE",
        "The file is not readable text. Only UTF-8 text files (.log or .txt) are accepted.",
    )


class TextChecker:
    """Checks text one chunk at a time, so the whole file never has to fit in memory.

    Accepts UTF-8, with or without a byte order mark. Rejects NUL bytes and invalid UTF-8,
    which are typical of binary files.
    """

    def __init__(self) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8-sig")(errors="strict")

    def feed(self, chunk: bytes) -> None:
        if b"\x00" in chunk:
            raise not_text_error()
        try:
            self._decoder.decode(chunk, final=False)
        except UnicodeDecodeError:
            raise not_text_error() from None

    def finish(self) -> None:
        """Call after the last chunk. Catches a multi-byte character cut off at the end."""
        try:
            self._decoder.decode(b"", final=True)
        except UnicodeDecodeError:
            raise not_text_error() from None
