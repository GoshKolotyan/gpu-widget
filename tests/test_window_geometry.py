from gpuwidget.window import (
    axis_labels,
    clamp_position,
    default_position,
    window_height,
)

WORK_AREA = (0, 0, 1920, 1080)  # x, y, width, height


def test_window_height_matches_the_spec_budget():
    # 10 + 28 + 4*64 + 16 + 12 + 14 + 22 + 16 + 16 + 10 = 400
    assert window_height(chart_count=4, show_storage=True, mount_count=1) == 400


def test_hiding_the_storage_block_drops_eighty_pixels():
    assert window_height(chart_count=4, show_storage=False, mount_count=1) == 320


def test_each_extra_chart_adds_a_panel_height():
    tall = window_height(chart_count=5, show_storage=True, mount_count=1)
    assert tall - 400 == 64


def test_each_extra_mount_adds_thirty_eight_pixels():
    two = window_height(chart_count=4, show_storage=True, mount_count=2)
    assert two - 400 == 38


def test_axis_labels_span_the_window():
    labels = axis_labels(120)
    assert labels[0] == (0.0, "-120s")
    assert labels[-1] == (1.0, "now")


def test_axis_has_a_midpoint_label():
    fractions = [f for f, _ in axis_labels(120)]
    assert 0.5 in fractions
    assert dict(axis_labels(120))[0.5] == "-60s"


def test_axis_labels_scale_with_the_configured_window():
    assert axis_labels(60)[0] == (0.0, "-60s")
    assert dict(axis_labels(60))[0.5] == "-30s"


def test_default_position_is_the_top_right_with_a_margin():
    x, y = default_position(WORK_AREA, width=420, height=400, margin=24)
    assert x == 1920 - 420 - 24
    assert y == 24


def test_clamp_leaves_an_onscreen_position_untouched():
    assert clamp_position(100, 100, 420, 400, WORK_AREA) == (100, 100)


def test_clamp_pulls_a_window_back_from_beyond_the_right_edge():
    x, _ = clamp_position(5000, 100, 420, 400, WORK_AREA)
    assert x == 1920 - 420


def test_clamp_pulls_a_window_back_from_negative_coordinates():
    assert clamp_position(-200, -50, 420, 400, WORK_AREA) == (0, 0)


def test_clamp_handles_a_window_larger_than_the_work_area():
    # A monitor smaller than the widget must not produce a negative origin.
    x, y = clamp_position(10, 10, 2000, 1200, WORK_AREA)
    assert (x, y) == (0, 0)
