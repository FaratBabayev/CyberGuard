"""Duplicate suppression for operational alerts (FR-28a): at most one alert per category
in 10 minutes. Critical incident alerts do not use this; they are limited once per
incident ID in the database instead (FR-28b, see rules.py).

The clock is passed in, so tests can move time forward without waiting.
"""
import threading
import time
from typing import Callable, Dict

COOLDOWN_SECONDS = 10 * 60


class Cooldown:
    def __init__(self, seconds: float = COOLDOWN_SECONDS, clock: Callable[[], float] = time.monotonic):
        self.seconds = seconds
        self._clock = clock
        self._last_sent: Dict[str, float] = {}
        self._lock = threading.Lock()  # alerts can be checked from several request threads

    def try_acquire(self, category: str) -> bool:
        """True if an alert of this category may be sent now (and remembers it was sent)."""
        now = self._clock()
        with self._lock:
            last = self._last_sent.get(category)
            if last is not None and now - last < self.seconds:
                return False
            self._last_sent[category] = now
            return True

    def release(self, category: str) -> None:
        """Forget the last send, for when the alert could not be delivered."""
        with self._lock:
            self._last_sent.pop(category, None)
