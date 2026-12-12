"""Storage block layout.

The pure half turns samples into rows of display fields. Each number is a
separate field rather than one pre-padded string: space padding does not
align under a proportional font, so the renderer right-aligns each field
at a fixed x instead. That makes column jitter structurally impossible.
"""

from dataclasses import dataclass

from .collectors.base import GAP_TEXT, Sample
from .collectors.disk import gb_ceil, percent

WARN_PERCENT = 90


@dataclass(frozen=True)
class StorageRow:
    mount: str
    percent: int | None
    fraction: float
    warn: bool
    used_text: str
    avail_text: str
    total_text: str


def _unavailable(mount: str) -> StorageRow:
    return StorageRow(
        mount=mount,
        percent=None,
        fraction=0.0,
        warn=False,
        used_text=GAP_TEXT,
        avail_text=GAP_TEXT,
        total_text=GAP_TEXT,
    )


def storage_rows(samples: list[Sample], mounts: list[str]) -> list[StorageRow]:
    """One row per configured mount, in config order."""
    by_key = {s.key: s for s in samples}
    rows: list[StorageRow] = []

    for mount in mounts:
        used = by_key.get(f"disk.used:{mount}")
        avail = by_key.get(f"disk.avail:{mount}")
        if used is None or avail is None or used.value is None or avail.value is None:
            rows.append(_unavailable(mount))
            continue

        pct = percent(used.value, avail.value)
        rows.append(
            StorageRow(
                mount=mount,
                percent=pct,
                fraction=min(max(pct / 100.0, 0.0), 1.0),
                warn=pct >= WARN_PERCENT,
                used_text=f"{gb_ceil(used.value)}",
                avail_text=f"{gb_ceil(avail.value)}",
                total_text=f"{gb_ceil(used.maximum)} GB",
            )
        )
    return rows
