"""Storage block layout.

The pure half turns samples into rows of display fields; the painting half
gives each mount a single line: label, usage bar, free space.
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
    avail_text: str


def _unavailable(mount: str) -> StorageRow:
    return StorageRow(
        mount=mount,
        percent=None,
        fraction=0.0,
        warn=False,
        avail_text=GAP_TEXT,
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
                avail_text=f"{gb_ceil(avail.value)} GB free",
            )
        )
    return rows


# --- painting ---------------------------------------------------------------

from . import theme
from .chart import draw_text

ROW_HEIGHT = 22
BAR_HEIGHT = 8
BAR_GAP = 10
MAX_LABEL_WIDTH = 90
TEXT_SIZE = 11.0

# Fixed column widths, so the bar does not change length as digits change.
FREE_WIDTH = 84
TEMP_WIDTH = 44


def storage_block_height(row_count: int) -> float:
    """Pixels the block occupies, excluding the gap above it.

    With no usable mount there is still one line, for the temperature.
    """
    return max(1, row_count) * ROW_HEIGHT


def row_labels(rows) -> list[str]:
    """A lone mount is just "SSD"; several need their paths to tell apart."""
    return ["SSD"] if len(rows) < 2 else [row.mount for row in rows]


def draw_storage_block(cr, width: float, rows, temp_text: str) -> float:
    """Paint one line per mount. Returns the height consumed."""
    baseline = 15
    label_width = 0.0
    for index, label in enumerate(row_labels(rows)):
        # Clip rather than let a long mount path run under the bar.
        cr.save()
        cr.rectangle(0, index * ROW_HEIGHT, MAX_LABEL_WIDTH, ROW_HEIGHT)
        cr.clip()
        advance = draw_text(
            cr, 0, index * ROW_HEIGHT + baseline, label, theme.TEXT, TEXT_SIZE
        )
        cr.restore()
        label_width = max(label_width, min(advance, MAX_LABEL_WIDTH))

    # The temperature belongs to the drive, not a mount, so it appears once.
    draw_text(cr, width, baseline, temp_text, theme.TEXT_DIM, TEXT_SIZE, right=True)

    bar_x = label_width + BAR_GAP
    free_right = width - TEMP_WIDTH
    bar_w = max(0.0, free_right - FREE_WIDTH - bar_x)
    for index, row in enumerate(rows):
        y = index * ROW_HEIGHT
        hue = theme.WARN if row.warn else theme.SERIES["mem.used"]
        cr.set_source_rgba(*theme.rgb(theme.GRID), theme.GRID_ALPHA)
        cr.rectangle(bar_x, y + 7, bar_w, BAR_HEIGHT)
        cr.fill()
        if row.fraction > 0:
            cr.set_source_rgba(*theme.rgb(hue), 0.85)
            cr.rectangle(bar_x, y + 7, bar_w * row.fraction, BAR_HEIGHT)
            cr.fill()
        draw_text(
            cr, free_right, y + baseline, row.avail_text,
            theme.WARN if row.warn else theme.TEXT, TEXT_SIZE, right=True,
        )
    return storage_block_height(len(rows))
