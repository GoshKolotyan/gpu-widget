"""System memory from /proc/meminfo.

Used memory is MemTotal - MemAvailable. MemAvailable is the kernel's own
estimate of what a new allocation could claim, which accounts for
reclaimable page cache; MemTotal - MemFree would count that cache as used
and make an idle system look full.
"""

from .base import Sample

PROC_MEMINFO = "/proc/meminfo"
KB_PER_GIB = 1048576.0


class MemoryCollector:
    def __init__(self, path: str = PROC_MEMINFO) -> None:
        self._path = path

    def describe(self) -> str:
        return "RAM"

    def read(self) -> list[Sample]:
        info = self._parse()
        total = info["MemTotal"] / KB_PER_GIB
        available = info["MemAvailable"] / KB_PER_GIB
        used = total - available
        return [
            Sample(
                key="mem.used",
                value=used,
                maximum=total,
                unit="GiB",
                text=f"{used:.1f} / {total:.0f} GB",
            )
        ]

    def _parse(self) -> dict[str, int]:
        wanted = {"MemTotal", "MemAvailable"}
        found: dict[str, int] = {}
        with open(self._path) as handle:
            for line in handle:
                label, _, rest = line.partition(":")
                if label in wanted:
                    found[label] = int(rest.split()[0])
                    if len(found) == len(wanted):
                        break
        missing = wanted - found.keys()
        if missing:
            raise ValueError(f"{self._path} lacks {sorted(missing)}")
        return found
