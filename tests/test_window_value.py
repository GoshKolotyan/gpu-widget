"""Unit tests for WidgetWindow state-update methods.

These instantiate a real Gtk.Window, so they need an X display; skipped
when DISPLAY is unset, matching test_smoke.py's convention, so the suite
stays green headless.
"""

import copy
import os

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("DISPLAY"), reason="needs an X display"
)

from gpuwidget.config import DEFAULTS
from gpuwidget.history import History
from gpuwidget import window as window_module
from gpuwidget.window import WidgetWindow

GLib = window_module.GLib


def make_window(on_move=None):
    config = copy.deepcopy(DEFAULTS)
    history = History(capacity=10)
    return WidgetWindow(config, history, capacity=10, on_move=on_move)


def test_a_gap_sample_retains_the_previously_known_maximum():
    # I2: one collector failure must not collapse two minutes of good
    # history to a flat baseline. A gap is signalled by maximum<=0 (that is
    # what app.py's gap Sample carries), and when that happens the chart's
    # scale for that key must hold its last real value, not reset to 0.
    window = make_window()
    try:
        window.set_value("gpu.vram", "8.2/12.0 GB", 12.0)
        window.set_value("gpu.vram", "—", 0.0)
        text, maximum = window._values["gpu.vram"]
        assert maximum == 12.0, "the scale must survive a gap, not collapse to 0"
        assert text == "—", "the gap text must still be shown"
    finally:
        window.destroy()


def test_a_healthy_sample_after_a_gap_still_uses_its_own_maximum():
    window = make_window()
    try:
        window.set_value("gpu.vram", "—", 0.0)
        window.set_value("gpu.vram", "9.0/12.0 GB", 12.0)
        text, maximum = window._values["gpu.vram"]
        assert maximum == 12.0
        assert text == "9.0/12.0 GB"
    finally:
        window.destroy()


def test_destroying_right_after_a_drag_still_saves_the_position():
    # I5: _on_destroy used to cancel a pending debounced save outright,
    # silently discarding a drag that happened within the last 500ms. It
    # must instead flush: remove the timer source but still invoke the
    # save once, with the already-captured coordinates.
    moves = []
    window = make_window(on_move=lambda x, y: moves.append((x, y)))
    try:
        window._pending_position = (321, 77)
        window._save_timer = GLib.timeout_add(500, window._save_position)
        window._on_destroy(window)
        assert moves == [(321, 77)], "the real dragged-to position must be saved"
        assert window._save_timer is None
    finally:
        window.destroy()
