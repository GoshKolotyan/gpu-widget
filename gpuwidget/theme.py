"""Palette, as fixed by the spec.

Kept in one module so chart, storage block and window cannot drift into
three slightly different greens.
"""

CARD = "#14161A"
GRID = "#FFFFFF"
GRID_ALPHA = 0.08
TEXT = "#E6E8EC"
TEXT_DIM = "#9AA0AA"
CAUTION = "#F0A24C"
WARN = "#F0564C"

FILL_ALPHA = 0.18
STROKE_WIDTH = 1.5

SERIES = {
    "gpu.util": "#76B900",
    "gpu.vram": "#4C9EF0",
    "cpu.util": "#F0A24C",
    "mem.used": "#B07CF0",
}

# Layers of the VRAM chart, one per process. Checked for color-blind
# separation and contrast against CARD; re-check before changing.
PROCESSES = ("#3987E5", "#C98500", "#D55181")
OTHER = "#6B7280"
LAYER_ALPHA = 0.55

LABELS = {
    "gpu.util": "GPU",
    "gpu.vram": "VRAM",
    "cpu.util": "CPU",
    "mem.used": "RAM",
}


def rgb(value: str) -> tuple[float, float, float]:
    """Convert '#RRGGBB' to cairo's 0.0-1.0 channel triple."""
    text = value.lstrip("#")
    if len(text) != 6:
        raise ValueError(f"expected #RRGGBB, got {value!r}")
    return tuple(int(text[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
