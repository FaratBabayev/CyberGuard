"""Normalization of application messages and endpoints for grouping (FR-06b, FR-06c).

Normalized messages are stored and will later be sent to Gemini (Phase 9), so they must not
contain usernames, IP addresses or other identifiers.

What is replaced, in this order:
1. e-mail addresses                      -> <email>
2. UUIDs                                 -> <uuid>
3. known usernames (see below)           -> <user>   (whole word, any letter case)
4. IPv4 addresses                        -> <ip>
5. IPv6 addresses (validated)            -> <ip>
6. hex IDs (8+ characters, with a letter and a digit) -> <hex>
7. usernames written as "user alice", "user=alice", "user 'alice'", "for user alice" -> <user>
8. numbers                               -> <n>

Known usernames: every username value that appears in the username field of any event in the
same analysis. Names shorter than 2 characters are ignored, so that words such as "a" are not masked.
"""
import ipaddress
import re
from functools import lru_cache
from typing import FrozenSet, Iterable, Optional, Pattern

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_IPV6_CANDIDATE = re.compile(r"(?<![0-9A-Za-z:])[0-9A-Fa-f:]{2,}(?![0-9A-Za-z:])")
_HEX_ID = re.compile(r"\b(?=[0-9a-fA-F]*[a-fA-F])(?=[0-9a-fA-F]*\d)[0-9a-fA-F]{8,}\b")
_USER_AFTER_PREPOSITION = re.compile(r"(?i)\b(for|by)\s+(user|account)\s+[A-Za-z0-9_.\-]+")
_USER_ASSIGNED = re.compile(r"(?i)\b(username|user|account)(\s*[=:]\s*|\s+['\"])([^\s'\",;]+)")
_NUMBER = re.compile(r"\b\d+(?:\.\d+)?\b")
MIN_USERNAME_LENGTH = 2


def known_usernames(usernames: Iterable[Optional[str]]) -> FrozenSet[str]:
    """Keep only usable username values (no empty values, no one-letter names)."""
    return frozenset(name for name in usernames if name and len(name) >= MIN_USERNAME_LENGTH)


@lru_cache(maxsize=256)
def _username_pattern(usernames: FrozenSet[str]) -> Optional[Pattern]:
    if not usernames:
        return None
    # Longest names first, so "bobby" is not split into "bob" + "by".
    alternatives = "|".join(re.escape(name) for name in sorted(usernames, key=len, reverse=True))
    return re.compile(r"(?<!\w)(?:" + alternatives + r")(?!\w)", re.IGNORECASE)


def _mask_ipv6(match: "re.Match[str]") -> str:
    token = match.group(0)
    if token.count(":") < 2:
        return token  # times such as 10:00:01 have two colons but are not IPv6
    try:
        ipaddress.IPv6Address(token)
    except ValueError:
        return token
    return "<ip>"


def normalize_message(message: str, usernames: Iterable[str] = ()) -> str:
    """Return the message with identifiers replaced by placeholders, whitespace collapsed.

    usernames: known usernames of the analysis (see known_usernames). Masked in any wording.
    """
    text = _EMAIL.sub("<email>", message)
    text = _UUID.sub("<uuid>", text)
    pattern = _username_pattern(known_usernames(usernames))
    if pattern is not None:
        text = pattern.sub("<user>", text)
    text = _IPV4.sub("<ip>", text)
    text = _IPV6_CANDIDATE.sub(_mask_ipv6, text)
    text = _HEX_ID.sub("<hex>", text)
    text = _USER_AFTER_PREPOSITION.sub(lambda m: f"{m.group(1)} {m.group(2)} <user>", text)
    text = _USER_ASSIGNED.sub(lambda m: f"{m.group(1)}{m.group(2)}<user>", text)
    text = _NUMBER.sub("<n>", text)
    return " ".join(text.split())


def normalize_endpoint(path: str) -> str:
    """Remove the query string and replace numeric path segments with {id}.

    /api/orders/77?x=1 becomes /api/orders/{id}
    """
    clean = path.split("?", 1)[0]
    return "/".join("{id}" if segment.isdigit() else segment for segment in clean.split("/"))
