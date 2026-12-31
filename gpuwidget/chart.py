"""Chart geometry and painting.

The geometry half is a pure function so it can be tested without a
display. Keep it free of `gi` imports.
"""


def series_to_points(
    values,
    maximum: float,
    width: float,
    height: float,
    capacity: int,
) -> list[list[tuple[float, float]]]:
    """Map a series to plot-space polylines, split at gaps.

    Right-anchored: the newest value lands on x = width, because the
    shared time axis labels that edge `now`. A partial series therefore
    leaves the left of the plot blank and grows leftward.

    Cairo's y axis grows downward, so 0 maps to y = height.
    """
    if capacity < 2 or width <= 0 or height <= 0 or not values:
        return []

    step = width / (capacity - 1)
    count = len(values)
    runs: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []

    for index, value in enumerate(values):
        if value is None:
            if current:
                runs.append(current)
                current = []
            continue
        x = width - (count - 1 - index) * step
        if x < 0.0:
            x = 0.0
        fraction = 0.0 if maximum <= 0 else value / maximum
        fraction = min(max(fraction, 0.0), 1.0)
        current.append((x, height - fraction * height))

    if current:
        runs.append(current)
    return runs


# --- painting ---------------------------------------------------------------
# cairo is pycairo, not gi: importing this module needs no display, which is
# what lets the pixel tests run headless.

import cairo

from . import theme

PANEL_HEIGHT = 64
TITLE_HEIGHT = 20
PLOT_BOTTOM_GAP = 4
LEGEND_ROW_HEIGHT = 15
LEGEND_BOTTOM_GAP = 6
LEGEND_VALUE_WIDTH = 60
# Fixed, so the window never resizes: fewer processes means a taller plot.
VRAM_PANEL_HEIGHT = 144
VALUE_SIZE = 15.0
FONT = "Cantarell"


def draw_text(
    cr, x: float, y: float, label: str, color: str, size: float,
    right=False, bold=False,
) -> float:
    """Paint one label and return its advance width."""
    weight = cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL
    cr.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, weight)
    cr.set_font_size(size)
    cr.set_source_rgb(*theme.rgb(color))
    advance = cr.text_extents(label).x_advance
    cr.move_to(x - advance if right else x, y)
    cr.show_text(label)
    return advance


def _gridlines(cr, width: float, plot_h: float) -> None:
    """Midpoint and top gridlines, plus the baseline."""
    cr.set_line_width(1.0)
    cr.set_source_rgba(*theme.rgb(theme.GRID), theme.GRID_ALPHA)
    for fraction in (0.0, 0.5, 1.0):
        y = TITLE_HEIGHT + plot_h - fraction * plot_h
        cr.move_to(0, y)
        cr.line_to(width, y)
    cr.stroke()


def draw_chart(
    cr,
    width: float,
    height: float,
    *,
    title: str,
    value_text: str,
    values,
    maximum: float,
    capacity: int,
    color: str,
) -> None:
    """Paint one metric panel: title row, gridlines, series."""
    draw_text(cr, 0, 14, title, theme.TEXT, 11.0)
    draw_text(cr, width, 14, value_text, color, VALUE_SIZE, right=True, bold=True)

    plot_y = TITLE_HEIGHT
    plot_w = max(0.0, width)
    plot_h = height - TITLE_HEIGHT - PLOT_BOTTOM_GAP
    _gridlines(cr, plot_w, plot_h)

    runs = series_to_points(values, maximum, plot_w, plot_h, capacity)
    if not runs:
        return

    red, green, blue = theme.rgb(color)
    cr.save()
    cr.translate(0, plot_y)

    for run in runs:
        if len(run) < 2:
            continue
        cr.move_to(run[0][0], plot_h)
        for x, y in run:
            cr.line_to(x, y)
        cr.line_to(run[-1][0], plot_h)
        cr.close_path()
        cr.set_source_rgba(red, green, blue, theme.FILL_ALPHA)
        cr.fill()

    cr.set_source_rgb(red, green, blue)
    cr.set_line_width(theme.STROKE_WIDTH)
    for run in runs:
        cr.move_to(*run[0])
        for point in run[1:]:
            cr.line_to(*point)
        cr.stroke()

    cr.restore()


def stack(layers) -> list[tuple]:
    """(layer, lower edge, upper edge) in GiB, with "other" at the bottom."""
    edges = []
    ordered = [l for l in layers if l.slot is None] + [
        l for l in layers if l.slot is not None
    ]
    base = [None if v is None else 0.0 for v in ordered[0].values] if ordered else []
    for layer in ordered:
        top = [None if v is None else b + v for b, v in zip(base, layer.values)]
        edges.append((layer, base, top))
        base = top
    return edges


def _fit(cr, label: str, width: float) -> str:
    """Shorten from the middle: both the folder and the config stay readable."""
    if cr.text_extents(label).x_advance <= width:
        return label
    keep = len(label) - 1
    while keep > 2:
        short = label[: (keep + 1) // 2] + "…" + label[-(keep // 2):]
        if cr.text_extents(short).x_advance <= width:
            return short
        keep -= 1
    return "…"


def layer_color(layer) -> str:
    return theme.OTHER if layer.slot is None else theme.PROCESSES[layer.slot]


def draw_stacked_chart(
    cr, width: float, height: float, *, title: str, value_text: str,
    layers, maximum: float, capacity: int,
) -> None:
    """Paint one panel as stacked process layers with a legend underneath."""
    draw_text(cr, 0, 14, title, theme.TEXT, 11.0)
    draw_text(cr, width, 14, value_text, theme.TEXT, VALUE_SIZE, right=True, bold=True)

    legend_h = len(layers) * LEGEND_ROW_HEIGHT + LEGEND_BOTTOM_GAP
    plot_h = height - TITLE_HEIGHT - PLOT_BOTTOM_GAP - legend_h
    _gridlines(cr, width, plot_h)

    cr.save()
    cr.translate(0, TITLE_HEIGHT)
    for layer, lower, upper in stack(layers):
        color = theme.rgb(layer_color(layer))
        lows = series_to_points(lower, maximum, width, plot_h, capacity)
        highs = series_to_points(upper, maximum, width, plot_h, capacity)
        for low, high in zip(lows, highs):
            cr.move_to(*low[0])
            for point in high:
                cr.line_to(*point)
            for point in reversed(low):
                cr.line_to(*point)
            cr.close_path()
            cr.set_source_rgba(*color, theme.LAYER_ALPHA)
            cr.fill()

            # Outline only where the layer has thickness, so a process draws
            # no line before it starts or after it exits.
            cr.set_source_rgb(*color)
            cr.set_line_width(theme.STROKE_WIDTH)
            for i in range(1, len(high)):
                if high[i - 1][1] < low[i - 1][1] or high[i][1] < low[i][1]:
                    cr.move_to(*high[i - 1])
                    cr.line_to(*high[i])
            cr.stroke()
    cr.restore()

    y = TITLE_HEIGHT + plot_h + PLOT_BOTTOM_GAP
    for layer in layers:
        ink = theme.TEXT if layer.alive else theme.TEXT_DIM
        cr.set_source_rgb(*theme.rgb(layer_color(layer)))
        cr.rectangle(0, y + 3, 8, 8)
        cr.fill()
        cr.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(10.0)
        label = _fit(cr, layer.label, width - 14 - LEGEND_VALUE_WIDTH)
        draw_text(cr, 14, y + 11, label, ink, 10.0)
        current = layer.values[-1] if layer.values else None
        if not layer.alive:
            text = "ended"
        else:
            text = "—" if current is None else f"{current:.1f} GB"
        draw_text(cr, width, y + 11, text, ink, 10.0, right=True)
        y += LEGEND_ROW_HEIGHT
