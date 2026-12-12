"""CPU utilization from /proc/stat.

The kernel exposes cumulative jiffy counters, not a percentage, so
utilization is the ratio of busy-time growth to total-time growth between
two reads. The first read has no predecessor and reports a gap.
"""

from .base import GAP_TEXT, Sample

PROC_STAT = "/proc/stat"


class CpuCollector:
    def __init__(self, path: str = PROC_STAT) -> None:
        self._path = path
        self._prev: tuple[int, int] | None = None

    def describe(self) -> str:
        return "CPU"

    def read(self) -> list[Sample]:
        busy, total = self._snapshot()
        prev, self._prev = self._prev, (busy, total)
        if prev is None:
            return [self._gap()]

        busy_delta = busy - prev[0]
        total_delta = total - prev[1]
        if total_delta <= 0:
            # Same jiffy as the previous read, or counters rolled over.
            return [self._gap()]

        pct = 100.0 * busy_delta / total_delta
        return [
            Sample(
                key="cpu.util",
                value=pct,
                maximum=100.0,
                unit="%",
                text=f"{pct:.0f}%",
            )
        ]

    def _snapshot(self) -> tuple[int, int]:
        """Return (busy_jiffies, total_jiffies) from the aggregate cpu line."""
        with open(self._path) as handle:
            fields = [int(v) for v in handle.readline().split()[1:]]
        # Field order: user nice system idle iowait irq softirq steal guest
        # guest_nice. Both idle and iowait count as not-busy.
        idle_all = fields[3] + fields[4]
        total = sum(fields)
        return total - idle_all, total

    @staticmethod
    def _gap() -> Sample:
        return Sample("cpu.util", None, 100.0, "%", GAP_TEXT)
