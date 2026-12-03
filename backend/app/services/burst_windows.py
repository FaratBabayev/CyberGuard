"""Sliding-window burst detection. Pure functions, no database access.

Window rules used by every rule in detection_rules.py:
- Windows are inclusive. Two entries exactly `window` apart are in the same window;
  a gap of one second more is not.
- A window "reaches the threshold" when it holds at least `threshold` entries.
- A burst is a run of consecutive windows that each reach the threshold. The run is
  one burst, so overlapping windows never create a second incident.
- The burst's peak count is the largest number of entries in any single window of the run.
  Severity uses this peak (FR-09a).
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, List, Sequence, Tuple


@dataclass(frozen=True)
class Burst:
    start: datetime          # time of the first entry in the burst
    end: datetime            # time of the last entry in the burst
    peak_count: int          # most entries in any single window of the burst
    payloads: Tuple[Any, ...]  # the payloads (for example event IDs) of every entry in the burst


def find_bursts(entries: Sequence[Tuple[datetime, Any]], window: timedelta,
                threshold: int) -> List[Burst]:
    """Find bursts in (time, payload) pairs. The input does not need to be sorted."""
    ordered = sorted(entries, key=lambda entry: entry[0])
    bursts: List[Burst] = []
    run = None  # dict with first/last index and peak count while a burst is open
    left = 0

    for right, (time_right, _) in enumerate(ordered):
        while time_right - ordered[left][0] > window:
            left += 1
        count = right - left + 1

        if count >= threshold:
            if run is None:
                run = {"first": left, "last": right, "peak": count}
            else:
                run["last"] = right
                run["peak"] = max(run["peak"], count)
        elif run is not None:
            bursts.append(_finish(ordered, run))
            run = None

    if run is not None:
        bursts.append(_finish(ordered, run))
    return bursts


def _finish(ordered, run: dict) -> Burst:
    members = ordered[run["first"]: run["last"] + 1]
    return Burst(
        start=members[0][0],
        end=members[-1][0],
        peak_count=run["peak"],
        payloads=tuple(payload for _, payload in members),
    )
