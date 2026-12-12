"""Fixed-size rolling history, one series per metric key."""

import math
from collections import deque


def capacity_for(history_seconds: int, poll_interval_ms: int) -> int:
    """Samples needed to cover the window, rounded up.

    Floored at 2: chart geometry divides by capacity - 1 to get the
    horizontal step, so a capacity of 1 would have no span.
    """
    if poll_interval_ms <= 0:
        raise ValueError("poll_interval_ms must be positive")
    samples = math.ceil(history_seconds * 1000 / poll_interval_ms)
    return max(2, samples)


class History:
    def __init__(self, capacity: int) -> None:
        if capacity < 2:
            raise ValueError("capacity must be at least 2")
        self._capacity = capacity
        self._series: dict[str, deque[float | None]] = {}

    @property
    def capacity(self) -> int:
        return self._capacity

    def push(self, key: str, value: float | None) -> None:
        series = self._series.get(key)
        if series is None:
            series = self._series[key] = deque(maxlen=self._capacity)
        series.append(value)

    def series(self, key: str) -> list[float | None]:
        """A copy, so a renderer cannot mutate stored history."""
        return list(self._series.get(key, ()))
