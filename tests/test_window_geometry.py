from gpuwidget.window import (
    axis_labels,
    clamp_position,
    default_position,
    window_height,
    work_area_for_position,
)

WORK_AREA = (0, 0, 1920, 1080)  # x, y, width, height


def test_window_height_matches_the_spec_budget():
    # 10 + 28 + 4*64 + 16 + 12 + 22 + 10 = 354
    assert window_height(chart_count=4, show_storage=True, mount_count=1) == 354


def test_hiding_the_storage_block_drops_its_pixels():
    assert window_height(chart_count=4, show_storage=False, mount_count=1) == 320


def test_each_extra_chart_adds_a_panel_height():
    tall = window_height(chart_count=5, show_storage=True, mount_count=1)
    assert tall - 354 == 64


def test_each_extra_mount_adds_one_line():
    two = window_height(chart_count=4, show_storage=True, mount_count=2)
    assert two - 354 == 22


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


# Real geometry from a two-monitor setup: a primary with a left dock and a
# top bar, and a secondary to its right with no panels at all.
DEL_PRIMARY = ((0, 0, 1920, 1080), (70, 27, 1850, 1053))
AOC_SECOND = ((1920, 0, 1920, 1080), (1920, 0, 1920, 1080))
MONITORS = [DEL_PRIMARY, AOC_SECOND]


def test_a_position_on_the_second_monitor_uses_that_monitors_work_area():
    assert work_area_for_position(3396, 656, MONITORS, 0) == AOC_SECOND[1]


def test_a_position_on_the_primary_uses_the_primary_work_area():
    assert work_area_for_position(100, 100, MONITORS, 0) == DEL_PRIMARY[1]


def test_a_position_on_no_monitor_falls_back_to_the_primary():
    # The monitor the position was saved on has since been unplugged.
    assert work_area_for_position(3396, 656, [DEL_PRIMARY], 0) == DEL_PRIMARY[1]


def test_an_unset_position_falls_back_to_the_primary():
    assert work_area_for_position(None, None, MONITORS, 0) == DEL_PRIMARY[1]


def test_membership_uses_geometry_not_work_area():
    # y=10 is above the primary's work area (which starts at y=27, below the
    # top bar) but still within its geometry, so it belongs to the primary
    # rather than falling through to the fallback.
    assert work_area_for_position(500, 10, MONITORS, 0) == DEL_PRIMARY[1]


def test_a_second_monitor_position_survives_clamping():
    # The regression this all exists for: clamping a second-monitor position
    # against the primary's work area used to drag x from 3396 back to 1500,
    # yanking the widget onto the wrong monitor on every launch.
    area = work_area_for_position(3396, 656, MONITORS, 0)
    assert clamp_position(3396, 656, 420, 400, area) == (3396, 656)


def test_listing_processes_makes_the_vram_panel_taller():
    assert window_height(4, True, 1, show_processes=True) == 434
