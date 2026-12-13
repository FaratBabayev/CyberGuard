"""Brute-force protection for sign-in: 5 failed attempts for the same username from the same IP
within 15 minutes block further attempts until the oldest failure is 15 minutes old (429).

Kept in memory: enough for a single-process local tool; a restart clears it (documented).
"""
import threading
import time
from collections import deque
from typing import Callable, Deque, Dict, Tuple

MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60


class LoginLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._failures: Dict[Tuple[str, str], Deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: Tuple[str, str]) -> Deque[float]:
        now = self._clock()
        failures = self._failures.get(key, deque())
        while failures and now - failures[0] >= WINDOW_SECONDS:
            failures.popleft()
        if not failures:
            self._failures.pop(key, None)
        return failures

    def blocked(self, username: str, ip: str) -> bool:
        with self._lock:
            return len(self._recent((username, ip))) >= MAX_FAILURES

    def record_failure(self, username: str, ip: str) -> None:
        with self._lock:
            key = (username, ip)
            failures = self._recent(key)
            failures.append(self._clock())
            self._failures[key] = failures

    def reset(self, username: str, ip: str) -> None:
        with self._lock:
            self._failures.pop((username, ip), None)
