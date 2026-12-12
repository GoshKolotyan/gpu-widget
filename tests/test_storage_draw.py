import cairo
import pytest

from gpuwidget.collectors.base import Sample
from gpuwidget.storage_block import (
    draw_storage_block,
    storage_block_height,
    storage_rows,
)

WIDTH = 400


def rows_for(used, avail, total):
    samples = [
        Sample("disk.used:/", used, total, "GiB", ""),
        Sample("disk.avail:/", avail, total, "GiB", ""),
    ]
    return storage_rows(samples, ["/"])


def render(rows, device_text="KINGSTON SNV2S1000G 931 GB"):
    height = int(storage_block_height(len(rows))) + 4
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, WIDTH, height)
    cr = cairo.Context(surface)
    cr.set_source_rgb(0.0, 0.0, 0.0)
    cr.paint()
    consumed = draw_storage_block(cr, WIDTH, rows, device_text)
    surface.flush()
    return surface, consumed


def pixel(surface, x, y):
    data = surface.get_data()
    offset = y * surface.get_stride() + x * 4
    return data[offset + 2], data[offset + 1], data[offset]


def test_height_matches_the_spec_budget_for_one_mount():
    # 14 label + 22 row + 16 detail + 16 device = 68
    assert storage_block_height(1) == 68


def test_each_extra_mount_adds_thirty_eight_pixels():
    assert storage_block_height(2) - storage_block_height(1) == 38


def test_drawing_returns_the_height_it_consumed():
    _, consumed = render(rows_for(198.28, 16.23, 226.06))
    assert consumed == storage_block_height(1)


def test_a_filled_bar_paints_pixels_near_the_left_of_the_bar():
    surface, _ = render(rows_for(80.0, 20.0, 100.0))
    # The bar row starts below the 14 px section label; sample inside it.
    # Data fill is #B07CF0 at 0.85 alpha: (r=176, g=124, b=240), so blue > red > green.
    # Test data 80/20 gives 80% which is < 90% threshold, so normal hue is used.
    r, g, b = pixel(surface, 60, 14 + 11)
    assert b > r > g, f"Expected blue-dominant pixel, got rgb=({r}, {g}, {b})"


def test_a_disk_at_or_above_ninety_percent_uses_the_warning_hue():
    warn_surface, _ = render(rows_for(95.0, 5.0, 100.0))
    ok_surface, _ = render(rows_for(10.0, 90.0, 100.0))
    warn_pixel = pixel(warn_surface, 60, 14 + 11)
    ok_pixel = pixel(ok_surface, 60, 14 + 11)
    # WARN is #F0564C (red-dominant: 240>76), normal is #B07CF0 (blue-dominant: 240>176).
    # Both happen to have red > green, so the distinction is red-versus-blue dominance.
    r_warn, g_warn, b_warn = warn_pixel
    r_ok, g_ok, b_ok = ok_pixel
    assert r_warn > b_warn, f"Warning pixel should be red-dominant, got rgb=({r_warn}, {g_warn}, {b_warn})"
    assert b_ok > r_ok, f"Normal pixel should be blue-dominant, got rgb=({r_ok}, {g_ok}, {b_ok})"
    assert warn_pixel != ok_pixel


def test_an_unavailable_row_draws_without_raising():
    surface, consumed = render(storage_rows([], ["/"]))
    assert consumed == storage_block_height(1)


def test_drawing_no_rows_still_draws_the_device_line():
    surface_with_text, consumed = render([])
    surface_no_text, _ = render([], device_text=" ")  # Single space to differ from default

    # The device line is in the last 16 pixels of the returned height.
    device_band_start = int(storage_block_height(0)) - 16

    # Surfaces should differ in the device-line band due to different text.
    def surfaces_differ_in_band(surf1, surf2, start_y, height):
        for y in range(start_y, start_y + height):
            for x in range(WIDTH):
                if pixel(surf1, x, y) != pixel(surf2, x, y):
                    return True
        return False

    assert consumed == storage_block_height(0)
    # Rendering with different device_text should produce different pixels in the band.
    assert surfaces_differ_in_band(surface_with_text, surface_no_text, device_band_start, 16), \
        "Different device_text should produce different pixels in device-line band"


def test_two_mounts_render_without_raising():
    samples = [
        Sample("disk.used:/", 10.0, 100.0, "GiB", ""),
        Sample("disk.avail:/", 90.0, 100.0, "GiB", ""),
        Sample("disk.used:/data", 5.0, 10.0, "GiB", ""),
        Sample("disk.avail:/data", 5.0, 10.0, "GiB", ""),
    ]
    rows = storage_rows(samples, ["/", "/data"])
    _, consumed = render(rows)
    assert consumed == storage_block_height(2)
