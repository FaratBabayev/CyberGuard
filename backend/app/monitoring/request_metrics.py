"""API request metrics kept in memory for the last 15 minutes (M1 response time, M2 error rate).

Every /api/v1 request is recorded with its route template (for example
/api/v1/incidents/{incident_id}, never the raw path with IDs), method, final HTTP status and
duration. Handled errors (for example 503 DATABASE_UNAVAILABLE) count as well as unhandled 500s,
so a database outage shows up in the error rate.

Kept in memory: cheap and enough for one backend process; a restart clears it (MONITORING.md).
"""
import math
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Deque, Iterable, List, Optional, Tuple

KEEP_SECONDS = 15 * 60
# Slow on purpose, so they would hide real slowness in the p95: uploads parse whole files and
# AI requests wait for Gemini (the AI has its own response-time metric, M5).
LATENCY_EXCLUDED: Tuple[Tuple[str, str], ...] = (
    ("POST", "/api/v1/analyses"),
    ("POST", "/api/v1/analyses/{analysis_id}/summary"),
    ("POST", "/api/v1/incidents/{incident_id}/explanation"),
)


@dataclass(frozen=True)
class Sample:
    at: float
    method: str
    route: str
    status: int
    duration_ms: float


def nearest_rank(values: Iterable[float], percent: float) -> Optional[float]:
    """Nearest-rank percentile (no interpolation): the value at rank ceil(p/100 * n)."""
    ordered = sorted(values)
    if not ordered:
        return None
    return ordered[max(0, math.ceil(percent / 100 * len(ordered)) - 1)]


class RequestMetrics:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._samples: Deque[Sample] = deque()
        self._lock = threading.Lock()

    def record(self, method: str, route: str, status: int, duration_ms: float) -> None:
        now = self._clock()
        with self._lock:
            self._samples.append(Sample(now, method, route, status, duration_ms))
            self._expire(now)

    def _expire(self, now: float) -> None:
        while self._samples and now - self._samples[0].at > KEEP_SECONDS:
            self._samples.popleft()

    def window(self, seconds: float) -> List[Sample]:
        now = self._clock()
        with self._lock:
            self._expire(now)
            return [sample for sample in self._samples if now - sample.at <= seconds]

    def p95_latency(self, seconds: float) -> Tuple[Optional[float], int]:
        """(p95 in ms, number of requests counted) over the window, without slow-by-design routes."""
        durations = [s.duration_ms for s in self.window(seconds)
                     if (s.method, s.route) not in LATENCY_EXCLUDED]
        return nearest_rank(durations, 95), len(durations)

    def error_rate(self, seconds: float) -> Tuple[Optional[float], int]:
        """(percentage of 5xx answers, number of requests) over the window."""
        samples = self.window(seconds)
        if not samples:
            return None, 0
        errors = sum(1 for s in samples if s.status >= 500)
        return 100.0 * errors / len(samples), len(samples)
