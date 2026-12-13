"""Rules every AI answer must pass before it is stored or shown (AI_DESIGN.md).

Each function returns a list of rule codes that failed ([] = the answer is valid). The codes are
short and contain no answer text, so they are safe to log and to store in ai_outputs.failure_reason
(the rejected answer itself is never stored: it could contain a leaked IP or username).

Explanation (FR-18)
  E1  the three headings, each once, in this order
  E2  at least two numbered steps under "Investigation steps:"
  E3  20 to 220 words
  E4  no full IPv4/IPv6 address and no e-mail address (privacy, FR-20)
  E5  no username of this analysis (privacy; also catches prompt injection that echoes data)
  E6  a severity named in the text equals the incident's stored severity
  E7  plain text: no Markdown symbols (# ` | *) after "**" bold markers are removed

Summary (FR-19)
  S1  the first line is exactly "Incidents: Critical N, High N, Medium N, Low N." and the numbers
      equal the counts in the database (checked before cutting)
  S2  at most 150 words (checked after cut_summary, which never cuts the first line)
  S3  = E4 (no full IP or e-mail)   S4 = E5 (no username)   S5 = E7 (no Markdown)
"""
import ipaddress
import re
from typing import Dict, Iterable, List

from backend.app.ai.sanitizer import _EMAIL, _IPV4, _IPV6_CANDIDATE, _username_pattern

HEADINGS = ("Why this may be suspicious:", "Possible risks:", "Investigation steps:")
EXPLANATION_MIN_WORDS = 20
EXPLANATION_MAX_WORDS = 220
SUMMARY_MAX_WORDS = 150
SEVERITY_WORDS = ("low", "medium", "high", "critical")

_NUMBERED_STEP = re.compile(r"^\s*\d+[.)]\s+\S", re.MULTILINE)
_SEVERITY_MENTION = re.compile(
    r"\b(low|medium|high|critical)[\s-]+severity\b"
    r"|\bseverity(?:\s+level)?\s*(?:is|of|was|:|=)?\s*(low|medium|high|critical)\b",
    re.IGNORECASE,
)
_MARKDOWN = re.compile(r"[#`|*]")


def clean(text: str) -> str:
    """The only repair made to an answer: remove "**" bold markers and outer whitespace."""
    return text.replace("**", "").strip()


def word_count(text: str) -> int:
    return len(text.split())


def has_full_ip_or_email(text: str) -> bool:
    if _IPV4.search(text) or _EMAIL.search(text):
        return True
    for match in _IPV6_CANDIDATE.finditer(text):
        if match.group(0).count(":") >= 2:
            try:
                ipaddress.IPv6Address(match.group(0))
                return True
            except ValueError:
                continue
    return False


def privacy_problems(text: str, usernames: Iterable[str], codes=("E4", "E5")) -> List[str]:
    problems = []
    if has_full_ip_or_email(text):
        problems.append(codes[0])
    pattern = _username_pattern(usernames)
    if pattern is not None and pattern.search(text):
        problems.append(codes[1])
    return problems


def _heading_positions(text: str) -> List[int]:
    positions = []
    for heading in HEADINGS:
        found = [m.start() for m in re.finditer(r"^\s*" + re.escape(heading), text, re.MULTILINE)]
        if len(found) != 1:
            return []
        positions.append(found[0])
    return positions


def explanation_problems(text: str, severity: str, usernames: Iterable[str] = ()) -> List[str]:
    """Rule codes the explanation breaks; [] when it may be stored and shown."""
    problems = []
    positions = _heading_positions(text)
    if not positions or positions != sorted(positions):
        problems.append("E1")
    steps_part = text.split(HEADINGS[2], 1)[1] if HEADINGS[2] in text else ""
    if len(_NUMBERED_STEP.findall(steps_part)) < 2:
        problems.append("E2")
    if not EXPLANATION_MIN_WORDS <= word_count(text) <= EXPLANATION_MAX_WORDS:
        problems.append("E3")
    problems += privacy_problems(text, usernames, ("E4", "E5"))
    for match in _SEVERITY_MENTION.finditer(text):
        named = (match.group(1) or match.group(2)).lower()
        if named != (severity or "").lower():
            problems.append("E6")
            break
    if _MARKDOWN.search(text):
        problems.append("E7")
    return problems


# --- Summary (FR-19) ---

def counts_line(counts: Dict[str, int]) -> str:
    """The required first line of a summary, from the database counts."""
    return (f"Incidents: Critical {counts.get('Critical', 0)}, High {counts.get('High', 0)}, "
            f"Medium {counts.get('Medium', 0)}, Low {counts.get('Low', 0)}.")


def first_line(text: str) -> str:
    for line in text.strip().splitlines():
        if line.strip():
            return line.strip()
    return ""


def cut_summary(text: str, limit: int = SUMMARY_MAX_WORDS) -> str:
    """Cut a long summary to `limit` words. The first line (the counts line) is never cut;
    only the text after it is shortened, ending with "…"."""
    text = text.strip()
    if word_count(text) <= limit:
        return text
    head, _, rest = text.partition("\n")
    budget = limit - word_count(head) - 1  # one word is kept for the "…"
    if budget <= 0:
        return head
    return head + "\n" + " ".join(rest.split()[:budget]).rstrip(",;:") + " …"


def summary_problems(text: str, counts: Dict[str, int], usernames: Iterable[str] = ()) -> List[str]:
    """Rule codes the (already cut) summary breaks; [] when it may be stored and shown."""
    problems = []
    if first_line(text) != counts_line(counts):
        problems.append("S1")
    if word_count(text) > SUMMARY_MAX_WORDS:
        problems.append("S2")
    problems += privacy_problems(text, usernames, ("S3", "S4"))
    if _MARKDOWN.search(text):
        problems.append("S5")
    return problems
