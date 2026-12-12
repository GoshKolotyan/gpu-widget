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


# --- painting ---------------------------------------------------------------

import cairo

from . import theme

BLOCK_LABEL_HEIGHT = 14
ROW_HEIGHT = 22
DETAIL_HEIGHT = 16
DEVICE_HEIGHT = 16

BAR_X = 44
BAR_HEIGHT = 8
MOUNT_X = 4
FONT = "Cantarell"

# Right edges for the three numeric columns, as fractions of width. Fixed
# positions are what keep the digits from jittering: each field is
# right-aligned to its own edge rather than padded with spaces, which
# would not align under a proportional font.
USED_RIGHT = 0.46
AVAIL_RIGHT = 0.70
TOTAL_RIGHT = 0.99


def storage_block_height(row_count: int) -> float:
    """Pixels the block occupies, excluding the gap above it."""
    return (
        BLOCK_LABEL_HEIGHT
        + row_count * (ROW_HEIGHT + DETAIL_HEIGHT)
        + DEVICE_HEIGHT
    )


def _text(cr, x, y, label, color, size, right=False):
    cr.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(size)
    cr.set_source_rgb(*theme.rgb(color))
    if right:
        x -= cr.text_extents(label).x_advance
    cr.move_to(x, y)
    cr.show_text(label)


def draw_storage_block(cr, width: float, rows, device_text: str) -> float:
    """Paint the STORAGE section. Returns the height consumed."""
    y = 0.0

    # Section label with a rule running to the right edge.
    _text(cr, MOUNT_X, 10, "STORAGE", theme.TEXT_DIM, 9.0)
    cr.set_line_width(1.0)
    cr.set_source_rgba(*theme.rgb(theme.GRID), theme.GRID_ALPHA)
    cr.move_to(MOUNT_X + 56, 7)
    cr.line_to(width - 4, 7)
    cr.stroke()
    y += BLOCK_LABEL_HEIGHT

    for row in rows:
        hue = theme.WARN if row.warn else theme.SERIES["mem.used"]
        _text(cr, MOUNT_X, y + 14, row.mount, theme.TEXT, 11.0)

        bar_w = max(0.0, width * TOTAL_RIGHT - 40 - BAR_X)
        bar_y = y + 7
        cr.set_source_rgba(*theme.rgb(theme.GRID), theme.GRID_ALPHA)
        cr.rectangle(BAR_X, bar_y, bar_w, BAR_HEIGHT)
        cr.fill()
        if row.fraction > 0:
            cr.set_source_rgba(*theme.rgb(hue), 0.85)
            cr.rectangle(BAR_X, bar_y, bar_w * row.fraction, BAR_HEIGHT)
            cr.fill()

        pct_text = "—" if row.percent is None else f"{row.percent}%"
        _text(cr, width - 4, y + 14, pct_text, theme.TEXT, 11.0, right=True)
        y += ROW_HEIGHT

        baseline = y + 11
        _text(cr, width * USED_RIGHT, baseline, row.used_text, theme.TEXT_DIM, 9.0, right=True)
        _text(cr, width * USED_RIGHT + 3, baseline, " used", theme.TEXT_DIM, 9.0)
        _text(cr, width * AVAIL_RIGHT, baseline, row.avail_text, theme.TEXT_DIM, 9.0, right=True)
        _text(cr, width * AVAIL_RIGHT + 3, baseline, " free", theme.TEXT_DIM, 9.0)
        _text(cr, width * TOTAL_RIGHT, baseline, row.total_text, theme.TEXT_DIM, 9.0, right=True)
        y += DETAIL_HEIGHT

    _text(cr, MOUNT_X, y + 11, f"SSD  {device_text}", theme.TEXT_DIM, 9.0)
    return y + DEVICE_HEIGHT
