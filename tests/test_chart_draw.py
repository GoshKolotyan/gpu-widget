"""Headless painting tests.

cairo renders to an in-memory ImageSurface with no display, so the
painting code is testable the same way the geometry is. FORMAT_RGB24 is
used so pixels can be compared without unpremultiplying alpha.
"""

import cairo
import pytest

from gpuwidget.chart import PANEL_HEIGHT, draw_chart

WIDTH = 400


def render(values, maximum=100.0, capacity=5, color="#76B900"):
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, WIDTH, PANEL_HEIGHT)
    cr = cairo.Context(surface)
    cr.set_source_rgb(0.0, 0.0, 0.0)
    cr.paint()
    draw_chart(
        cr,
        WIDTH,
        PANEL_HEIGHT,
        title="GPU Utilization",
        value_text="99%",
        values=values,
        maximum=maximum,
        capacity=capacity,
        color=color,
    )
    surface.flush()
    return surface


def pixel(surface, x, y):
    """Return (r, g, b) at x, y. RGB24 is stored BGRX on little-endian."""
    data = surface.get_data()
    offset = y * surface.get_stride() + x * 4
    return data[offset + 2], data[offset + 1], data[offset]


def test_a_full_series_paints_the_series_hue_inside_the_plot():
    surface = render([100.0] * 5)
    r, g, b = pixel(surface, WIDTH // 2, PANEL_HEIGHT - 10)
    # #76B900 is green-dominant; the fill is alpha-blended over black, so
    # assert the channel ordering rather than exact values.
    assert g > r > b
    assert g > 10, "plot area should not be left black"


def test_an_empty_series_leaves_the_plot_unpainted():
    surface = render([])
    r, g, b = pixel(surface, WIDTH // 2, PANEL_HEIGHT - 10)
    assert (r, g, b) == (0, 0, 0)


def test_an_all_gap_series_leaves_the_plot_unpainted():
    surface = render([None, None, None])
    r, g, b = pixel(surface, WIDTH // 2, PANEL_HEIGHT - 10)
    assert (r, g, b) == (0, 0, 0)


def test_a_right_anchored_partial_series_leaves_the_left_blank():
    surface = render([100.0], capacity=5)
    left = pixel(surface, 10, PANEL_HEIGHT - 10)
    assert left == (0, 0, 0), "the left of the plot must stay empty"


def test_a_zero_series_paints_nothing_tall():
    surface = render([0.0] * 5)
    # A flat zero line sits on the baseline, so the upper plot stays black.
    assert pixel(surface, WIDTH // 2, 30) == (0, 0, 0)


def test_the_series_color_is_honored():
    surface = render([100.0] * 5, color="#4C9EF0")
    r, g, b = pixel(surface, WIDTH // 2, PANEL_HEIGHT - 10)
    assert b > g > r, "#4C9EF0 is blue-dominant"


def test_the_series_stroke_is_rendered():
    # Sample at y=20 where the stroke line sits for a flat 100% series.
    # With stroke: green ~149. Without: ~33 (pure fill math: 0.18 * 185).
    # Threshold of 80 sits in the 3-4x gap, tolerates sub-pixel jitter.
    surface = render([100.0] * 5)
    r, g, b = pixel(surface, WIDTH // 2, 20)
    assert g > 80, "stroke should brighten the series line"


def test_drawing_a_zero_maximum_series_does_not_raise():
    render([5.0, 7.0], maximum=0.0)


def test_panel_height_matches_the_spec_budget():
    assert PANEL_HEIGHT == 64


def test_the_current_value_is_painted_in_the_series_hue():
    surface = render([], color="#4C9EF0")
    title_row = [pixel(surface, x, y) for x in range(WIDTH - 40, WIDTH) for y in range(18)]
    assert any(b > g > r and b > 150 for r, g, b in title_row)


def test_the_plot_uses_the_full_width():
    surface = render([100.0] * 5)
    assert pixel(surface, 3, PANEL_HEIGHT - 10) != (0, 0, 0)
