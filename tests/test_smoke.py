"""Launches the real widget against the real display.

Skipped when DISPLAY is unset so the suite stays green headless.
"""

import os
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("DISPLAY"), reason="needs an X display"
)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_widget_starts_ticks_and_exits_cleanly(tmp_path):
    config = tmp_path / "config.json"
    proc = subprocess.Popen(
        [sys.executable, "-c",
         "import sys; from gpuwidget.app import main; sys.exit(main())",
         str(config)],
        cwd=REPO,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        # Three ticks at the default 1000 ms interval, plus startup slack.
        time.sleep(3.5)
        assert proc.poll() is None, (
            "widget exited early:\n"
            + proc.communicate()[1].decode(errors="replace")
        )
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)

    assert config.exists(), "a config file should have been written"


def test_widget_writes_its_window_geometry_into_the_config(tmp_path):
    import json

    config = tmp_path / "config.json"
    proc = subprocess.Popen(
        [sys.executable, "-c",
         "import sys; from gpuwidget.app import main; sys.exit(main())",
         str(config)],
        cwd=REPO,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        time.sleep(2.5)
    finally:
        proc.terminate()
        proc.wait(timeout=5)

    data = json.loads(config.read_text())
    assert data["window"]["width"] == 420
    # Taller when a GPU is present: the VRAM panel then lists processes.
    assert data["window"]["height"] in (354, 434)


def test_widget_survives_a_window_method_that_always_raises(tmp_path, caplog):
    """Regression for the tick guard in app.tick().

    GLib silently removes a timeout source whose callback raises, which
    would freeze the widget forever while it kept looking alive (the last
    painted frame just never changes again). tick() wraps the real work in
    try/except and always returns True so GLib keeps calling it. This
    proves that guarantee against the real main() and a real GLib main
    loop, not just a unit test of tick() in isolation: it runs the actual
    app with a window whose set_value() raises on every call, and checks
    that several tick failures were logged rather than only the first.

    To confirm this test actually pins the behaviour, the try/except in
    app.tick() was temporarily removed and this test was re-run: it failed
    (the subprocess exited early, propagating the RuntimeError out of the
    GLib callback). The try/except was then restored and the test passes
    again.
    """
    config = tmp_path / "config.json"
    harness = tmp_path / "harness.py"
    harness.write_text(
        """
import logging
import sys

sys.path.insert(0, %r)

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import GLib

import gpuwidget.app as app
import gpuwidget.window as window

config_path = sys.argv[1]

logging.basicConfig(level=logging.ERROR, stream=sys.stderr,
                     format="EXC-MARKER %%(message)s")

real_window = window.WidgetWindow


class ExplodingWindow(real_window):
    def set_value(self, key, text, maximum):
        raise RuntimeError("window broken on purpose")


window.WidgetWindow = ExplodingWindow
app.WidgetWindow = ExplodingWindow

# Fast polling so several ticks happen within the test's short budget.
import gpuwidget.config as config_mod

_orig_load = config_mod.load


def fast_load(path=None):
    cfg = _orig_load(path)
    cfg["poll_interval_ms"] = 50
    return cfg


app.load = fast_load

sys.exit(app.main([config_path]))
""" % REPO
    )

    proc = subprocess.Popen(
        [sys.executable, str(harness), str(config)],
        cwd=REPO,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        time.sleep(2.0)
        assert proc.poll() is None, "widget must not exit when a tick raises"
    finally:
        proc.terminate()
        try:
            stderr = proc.communicate(timeout=5)[1].decode(errors="replace")
        except subprocess.TimeoutExpired:
            proc.kill()
            stderr = proc.communicate(timeout=5)[1].decode(errors="replace")

    marker_count = stderr.count("EXC-MARKER")
    assert marker_count >= 3, (
        "expected several logged tick failures, got "
        f"{marker_count}:\n{stderr}"
    )
