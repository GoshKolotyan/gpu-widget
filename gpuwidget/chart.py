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
TITLE_HEIGHT = 16
PLOT_HEIGHT = 44
Y_LABEL_WIDTH = 26
FONT = "Cantarell"


def _y_scale_label(fraction: float, maximum: float) -> str:
    """Compute y-axis label for a scale fraction. Percent: 0/50/100. Bytes: 0/half/max."""
    return f"{fraction * maximum:.0f}"


def _text(cr, x: float, y: float, label: str, color: str, size: float, right=False):
    cr.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(size)
    cr.set_source_rgb(*theme.rgb(color))
    if right:
        x -= cr.text_extents(label).x_advance
    cr.move_to(x, y)
    cr.show_text(label)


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
    """Paint one metric panel: title row, y labels, gridlines, series."""
    _text(cr, 0, 11, title, theme.TEXT, 11.0)
    _text(cr, width, 11, value_text, theme.TEXT, 11.0, right=True)

    plot_x = Y_LABEL_WIDTH
    plot_y = TITLE_HEIGHT
    plot_w = max(0.0, width - Y_LABEL_WIDTH)
    plot_h = PLOT_HEIGHT

    # Gridlines at the midpoint and top, plus the baseline.
    cr.set_line_width(1.0)
    cr.set_source_rgba(*theme.rgb(theme.GRID), theme.GRID_ALPHA)
    for fraction in (0.0, 0.5, 1.0):
        y = plot_y + plot_h - fraction * plot_h
        cr.move_to(plot_x, y)
        cr.line_to(plot_x + plot_w, y)
    cr.stroke()

    # Y scale labels: 0/half/max. Percentages get 0/50/100 since maximum=100.0;
    # byte metrics get 0/half/total (e.g., 0/6/12 for a 12 GiB scale).
    for fraction in (1.0, 0.5, 0.0):
        label = _y_scale_label(fraction, maximum)
        y = plot_y + plot_h - fraction * plot_h + 3
        _text(cr, plot_x - 4, y, label, theme.TEXT_DIM, 8.0, right=True)

    runs = series_to_points(values, maximum, plot_w, plot_h, capacity)
    if not runs:
        return

    red, green, blue = theme.rgb(color)
    cr.save()
    cr.translate(plot_x, plot_y)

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
