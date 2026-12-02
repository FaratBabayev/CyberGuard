"""The three supported log formats (D-03) and field extraction for each.

Each parser takes one line and returns a ParsedEvent, or None when the line is not that format
or cannot be interpreted. parse_line tries the formats in turn, so a file may mix formats.

Missing fields are None. Nothing is guessed:
- Syslog lines have no year or timezone. The upload year is used and the time is read as UTC.
- Web lines carry their own timezone offset. The time is converted to UTC.
"""
import ipaddress
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

UTC = timezone.utc
MAX_LINE_LENGTH = 4096  # longer lines are skipped, which keeps the regular expressions fast

MONTHS = {"Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
          "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12}


@dataclass(frozen=True)
class ParsedEvent:
    """Fields extracted from one line. The raw line is not kept."""
    occurred_at: Optional[datetime]
    log_level: Optional[str]
    event_type: str
    outcome: Optional[str]
    username: Optional[str]
    source_ip: Optional[str]
    endpoint: Optional[str]
    http_method: Optional[str]
    http_status: Optional[int]
    component: Optional[str]
    message: Optional[str]


# --- Format 1: authentication (syslog style) ---
# Jan 10 10:00:01 host sshd[1234]: Failed password for alice from 203.0.113.10 port 22 ssh2
SYSLOG_RE = re.compile(
    r"^(?P<month>[A-Za-z]{3}) +(?P<day>\d{1,2}) (?P<time>\d{2}:\d{2}:\d{2}) "
    r"(?P<host>\S+) (?P<process>[^\s:\[]+)(?:\[\d+\])?: (?P<message>.+)$"
)
# Each entry: (pattern, event_type, outcome, description)
AUTH_MESSAGE_RULES = (
    (re.compile(r"^Failed password for (?:invalid user )?(?P<user>\S+) from (?P<ip>\S+)(?: port \d+)?"),
     "login_failure", "failure", "Failed password"),
    (re.compile(r"^Accepted (?:password|publickey) for (?P<user>\S+) from (?P<ip>\S+)(?: port \d+)?"),
     "login_success", "success", "Accepted login"),
)


def parse_syslog_line(line: str, upload_year: int) -> Optional[ParsedEvent]:
    header = SYSLOG_RE.match(line)
    if header is None:
        return None
    month = MONTHS.get(header.group("month"))
    if month is None:
        return None
    try:
        hour, minute, second = (int(part) for part in header.group("time").split(":"))
        occurred_at = datetime(upload_year, month, int(header.group("day")),
                               hour, minute, second, tzinfo=UTC)
    except ValueError:  # for example Feb 30 or hour 25
        return None

    message = header.group("message")
    for pattern, event_type, outcome, description in AUTH_MESSAGE_RULES:
        match = pattern.match(message)
        if match is None:
            continue
        if not _is_ip(match.group("ip")):
            return None
        return ParsedEvent(
            occurred_at=occurred_at, log_level=None, event_type=event_type, outcome=outcome,
            username=match.group("user"), source_ip=match.group("ip"), endpoint=None,
            http_method=None, http_status=None, component=None, message=description,
        )
    return None  # a syslog line, but not one of the authentication messages we know


# --- Format 2: application error log ---
# 2026-01-10 10:00:01 ERROR [payment] Connection to database timed out (code 1042)
APP_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2}) (?P<time>\d{2}:\d{2}:\d{2}) "
    r"(?P<level>DEBUG|INFO|WARN|WARNING|ERROR|CRITICAL|FATAL) "
    r"\[(?P<component>[A-Za-z0-9_.\-]{1,64})\] (?P<message>.+)$"
)
APP_ERROR_LEVELS = ("ERROR", "CRITICAL", "FATAL")


def parse_app_line(line: str) -> Optional[ParsedEvent]:
    match = APP_RE.match(line)
    if match is None:
        return None
    try:
        occurred_at = datetime.strptime(
            f"{match.group('date')} {match.group('time')}", "%Y-%m-%d %H:%M:%S"
        ).replace(tzinfo=UTC)
    except ValueError:
        return None

    level = match.group("level")
    return ParsedEvent(
        occurred_at=occurred_at, log_level=level,
        event_type="app_error" if level in APP_ERROR_LEVELS else "app_message",
        outcome=None, username=None, source_ip=None, endpoint=None, http_method=None,
        http_status=None, component=match.group("component"),
        message=match.group("message").rstrip(),
    )


# --- Format 3: web server access log (Common Log Format) ---
# 203.0.113.5 - - [10/Jan/2026:10:00:01 +0000] "GET /api/orders HTTP/1.1" 503 512
WEB_RE = re.compile(
    r'^(?P<ip>\S+) \S+ (?P<user>\S+) \[(?P<timestamp>[^\]]+)\] '
    r'"(?P<method>[A-Z]{3,10}) (?P<target>[^ "]+)(?: HTTP/[0-9.]+)?" '
    r"(?P<status>\d{3}) (?:\d+|-)$"
)
WEB_TIMESTAMP_RE = re.compile(
    r"^(?P<day>\d{2})/(?P<month>[A-Za-z]{3})/(?P<year>\d{4}):"
    r"(?P<hour>\d{2}):(?P<minute>\d{2}):(?P<second>\d{2}) (?P<sign>[+-])(?P<tz_hours>\d{2})(?P<tz_minutes>\d{2})$"
)


def parse_web_timestamp(text: str) -> Optional[datetime]:
    """Convert '10/Jan/2026:10:00:01 +0000' to a UTC datetime. Returns None if invalid."""
    match = WEB_TIMESTAMP_RE.match(text)
    month = MONTHS.get(match.group("month")) if match else None
    if match is None or month is None:
        return None
    offset = timedelta(hours=int(match.group("tz_hours")), minutes=int(match.group("tz_minutes")))
    if match.group("sign") == "-":
        offset = -offset
    try:
        local = datetime(int(match.group("year")), month, int(match.group("day")),
                         int(match.group("hour")), int(match.group("minute")),
                         int(match.group("second")), tzinfo=timezone(offset))
    except ValueError:
        return None
    return local.astimezone(UTC)


def parse_web_line(line: str) -> Optional[ParsedEvent]:
    match = WEB_RE.match(line)
    if match is None or not _is_ip(match.group("ip")):
        return None
    status = int(match.group("status"))
    if not 100 <= status <= 599:
        return None
    occurred_at = parse_web_timestamp(match.group("timestamp"))
    if occurred_at is None:
        return None

    user = match.group("user")
    return ParsedEvent(
        occurred_at=occurred_at, log_level=None, event_type="http_request", outcome=None,
        username=None if user == "-" else user,
        source_ip=match.group("ip"),
        endpoint=match.group("target").split("?", 1)[0],
        http_method=match.group("method"), http_status=status,
        component=None, message=None,
    )


def parse_line(line: str, upload_year: int) -> Optional[ParsedEvent]:
    """Try each supported format in turn. Returns None if the line cannot be interpreted."""
    if len(line) > MAX_LINE_LENGTH:
        return None
    return (
        parse_syslog_line(line, upload_year)
        or parse_app_line(line)
        or parse_web_line(line)
    )


def _is_ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True
