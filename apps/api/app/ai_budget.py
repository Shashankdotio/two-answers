"""Daily LLM call budget (in memory; resets at UTC midnight and on restart).

It is a safety net on top of the provider's own quota, which is the hard cap.
"""

import os
import threading
import time
from collections.abc import Callable


class DailyBudget:
    def __init__(self, limit: int, clock: Callable[[], float] = time.time) -> None:
        self.limit = limit
        self._clock = clock
        self._lock = threading.Lock()
        self._day = self._today()
        self._used = 0

    @classmethod
    def from_env(cls) -> "DailyBudget":
        try:
            limit = int(os.environ.get("TWOANSWERS_AI_DAILY_CALLS", "200"))
        except ValueError:
            limit = 200
        return cls(max(limit, 0))

    def _today(self) -> int:
        return int(self._clock() // 86400)

    def try_acquire(self) -> bool:
        with self._lock:
            today = self._today()
            if today != self._day:
                self._day, self._used = today, 0
            if self._used >= self.limit:
                return False
            self._used += 1
            return True

    @property
    def remaining(self) -> int:
        with self._lock:
            if self._today() != self._day:
                return self.limit
            return max(self.limit - self._used, 0)
