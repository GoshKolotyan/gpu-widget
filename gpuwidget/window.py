"""The widget window: hints, layout, dragging, context menu.

The geometry helpers at the top encode the spec's pixel budget and are
kept free of gi imports so they test without a display.
"""

from .chart import PANEL_HEIGHT, VRAM_PANEL_HEIGHT
from .storage_block import storage_block_height

TOP_PAD = 10
HEADER_HEIGHT = 28
AXIS_HEIGHT = 16
BLOCK_GAP = 12
BOTTOM_PAD = 10
DEFAULT_MARGIN = 24


def window_height(
    chart_count: int, show_storage: bool, mount_count: int,
    show_processes: bool = False,
) -> int:
    """Total window height for the given content, per the spec's budget."""
    height = (
        TOP_PAD
        + HEADER_HEIGHT
        + chart_count * PANEL_HEIGHT
        + AXIS_HEIGHT
        + BOTTOM_PAD
    )
    if show_processes:
        height += VRAM_PANEL_HEIGHT - PANEL_HEIGHT
    if show_storage:
        height += BLOCK_GAP + int(storage_block_height(mount_count))
    return height


def axis_labels(history_seconds: int) -> list[tuple[float, str]]:
    """Shared time axis: oldest at the left, `now` at the right."""
    return [
        (0.0, f"-{history_seconds}s"),
        (0.5, f"-{history_seconds // 2}s"),
        (1.0, "now"),
    ]


def default_position(
    work_area, width: int, height: int, margin: int = DEFAULT_MARGIN
) -> tuple[int, int]:
    """Top-right of the work area, inset by `margin`."""
    area_x, area_y, area_w, _ = work_area
    return area_x + area_w - width - margin, area_y + margin


def work_area_for_position(x, y, monitors, primary_index: int = 0):
    """Work area of the monitor a saved position belongs to.

    `monitors` is a list of (geometry, work_area) pairs, each a 4-tuple of
    (x, y, width, height). Membership is tested against the GEOMETRY, not
    the work area, because a window may legitimately sit under a panel or
    dock and still belong to that monitor.

    Falls back to the primary when the position is on no monitor at all —
    which is what happens when the monitor it was saved on has since been
    unplugged — so the widget comes back somewhere visible rather than
    off-screen.
    """
    if x is not None and y is not None:
        for geometry, work_area in monitors:
            gx, gy, gw, gh = geometry
            if gx <= x < gx + gw and gy <= y < gy + gh:
                return work_area
    return monitors[primary_index][1]


def clamp_position(
    x: int, y: int, width: int, height: int, work_area
) -> tuple[int, int]:
    """Keep the window inside the work area after a monitor change."""
    area_x, area_y, area_w, area_h = work_area
    max_x = max(area_x, area_x + area_w - width)
    max_y = max(area_y, area_y + area_h - height)
    return (
        min(max(x, area_x), max_x),
        min(max(y, area_y), max_y),
    )


# --- the window -------------------------------------------------------------

import gi

gi.require_version("Gtk", "3.0")
# This host also has gir1.2-gtk-4.0 installed. Without pinning Gdk
# explicitly, PyGObject resolves an unpinned namespace to the newest
# typelib available (4.0) regardless of the Gtk pin above, which raises
# a RepositoryError once something else in the process touches Gdk 3.0.
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

import cairo  # noqa: E402

from . import theme  # noqa: E402
from .chart import draw_chart, draw_stacked_chart, draw_text  # noqa: E402
from .storage_block import draw_storage_block  # noqa: E402

CORNER_RADIUS = 12.0
SAVE_DEBOUNCE_MS = 500


class WidgetWindow(Gtk.Window):
    """Undecorated always-on-top card that paints its whole surface."""

    def __init__(self, config: dict, history, capacity: int, on_move=None, vram=None):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self._config = config
        self._history = history
        self._capacity = capacity
        self._on_move = on_move
        self._vram = vram
        self._save_timer = None
        self._pending_position = None

        self._header = ""
        self._readings: list[tuple[str, str]] = []
        self._values: dict[str, tuple[str, float]] = {}
        self._rows = []
        self._temp_text = ""
        self.paused = False

        self._charts = list(config["charts"])
        self._show_storage = bool(config["show_storage_block"])

        width = config["window"]["width"]
        height = config["window"]["height"]
        self.set_default_size(width, height)
        self.set_size_request(width, height)

        self._apply_widget_hints()
        self._apply_transparency()
        self._place()

        self.set_app_paintable(True)
        self.connect("draw", self._on_draw)
        self.connect("button-press-event", self._on_button_press)
        self.connect("configure-event", self._on_configure)
        self.connect("destroy", self._on_destroy)
        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.STRUCTURE_MASK
        )

    # -- window manager hints ------------------------------------------------

    def _apply_widget_hints(self) -> None:
        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_resizable(False)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        self.stick()

    def _apply_transparency(self) -> None:
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)
            self._translucent = True
        else:
            # No compositor: fall back to an opaque card rather than failing.
            self._translucent = False

    def _monitors(self):
        """Every monitor as (geometry, work_area), plus the primary's index."""
        display = Gdk.Display.get_default()
        primary = display.get_primary_monitor()
        primary_geometry = primary.get_geometry() if primary is not None else None

        monitors = []
        primary_index = 0
        for index in range(display.get_n_monitors()):
            monitor = display.get_monitor(index)
            geometry, work_area = monitor.get_geometry(), monitor.get_workarea()
            if primary_geometry is not None and (
                geometry.x == primary_geometry.x and geometry.y == primary_geometry.y
            ):
                primary_index = index
            monitors.append(
                (
                    (geometry.x, geometry.y, geometry.width, geometry.height),
                    (work_area.x, work_area.y, work_area.width, work_area.height),
                )
            )
        return monitors, primary_index

    def _work_area(self, x=None, y=None):
        monitors, primary_index = self._monitors()
        return work_area_for_position(x, y, monitors, primary_index)

    def _place(self) -> None:
        window = self._config["window"]
        if window["x"] is None or window["y"] is None:
            area = self._work_area()
            x, y = default_position(area, window["width"], window["height"])
        else:
            # Clamp against the monitor the saved position is on, not the
            # primary: clamping a second-monitor position against the
            # primary's work area drags the widget back onto the wrong
            # monitor on every launch.
            area = self._work_area(window["x"], window["y"])
            x, y = clamp_position(
                window["x"], window["y"], window["width"], window["height"], area
            )
        self.move(x, y)

    # -- state fed by app.py -------------------------------------------------

    def set_header(self, name: str, readings) -> None:
        self._header = name
        self._readings = readings

    def set_value(self, key: str, text: str, maximum: float) -> None:
        # A gap sample carries maximum=0.0 (app.py has no real scale to
        # offer when a collector fails this tick). Overwriting the stored
        # scale with that 0 would hit chart.py's maximum<=0 guard, which
        # clamps every *retained* sample in history to the baseline too --
        # turning two minutes of real history into a false flat line.
        # Keep the last known-good scale across a gap; only the text
        # (which still shows the gap glyph) and the chart's own gap
        # splitting need to change.
        if maximum <= 0:
            _, previous_maximum = self._values.get(key, ("—", 100.0))
            self._values[key] = (text, previous_maximum)
        else:
            self._values[key] = (text, maximum)

    def set_storage(self, rows, temp_text: str) -> None:
        self._rows = rows
        self._temp_text = temp_text

    def redraw(self) -> None:
        self.queue_draw()

    def toggle_pause(self) -> None:
        self.paused = not self.paused

    # -- painting ------------------------------------------------------------

    def _on_draw(self, _widget, cr) -> bool:
        width = self.get_allocated_width()
        height = self.get_allocated_height()

        cr.set_operator(cairo.OPERATOR_SOURCE)
        alpha = self._config["opacity"] if self._translucent else 1.0
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        self._rounded_rect(cr, 0.5, 0.5, width - 1, height - 1, CORNER_RADIUS)
        cr.set_source_rgba(*theme.rgb(theme.CARD), alpha)
        cr.fill()

        cr.save()
        cr.translate(10, TOP_PAD)
        inner = width - 20

        self._draw_header(cr, inner)
        cr.translate(0, HEADER_HEIGHT)

        for key in self._charts:
            text, maximum = self._values.get(key, ("—", 100.0))
            panel_height = PANEL_HEIGHT
            if key == "gpu.vram" and self._vram is not None:
                panel_height = VRAM_PANEL_HEIGHT
                layers = self._vram.layers()
                if layers:
                    draw_stacked_chart(
                        cr,
                        inner,
                        panel_height,
                        title=theme.LABELS[key],
                        value_text=text,
                        layers=layers,
                        maximum=maximum,
                        capacity=self._capacity,
                    )
                    cr.translate(0, panel_height)
                    continue
            draw_chart(
                cr,
                inner,
                panel_height,
                title=theme.LABELS.get(key, key),
                value_text=text,
                values=self._history.series(key),
                maximum=maximum,
                capacity=self._capacity,
                color=theme.SERIES.get(key, theme.TEXT),
            )
            cr.translate(0, panel_height)

        self._draw_axis(cr, inner)
        cr.translate(0, AXIS_HEIGHT)

        if self._show_storage:
            cr.translate(0, BLOCK_GAP)
            draw_storage_block(cr, inner, self._rows, self._temp_text)

        cr.restore()
        return False

    def _draw_header(self, cr, width: float) -> None:
        draw_text(cr, 0, 14, self._header, theme.TEXT, 13.0, bold=True)
        x = width
        for text, color in reversed(self._readings):
            x -= draw_text(cr, x, 14, text, color, 12.0, right=True) + 12

    def _draw_axis(self, cr, width: float) -> None:
        cr.select_font_face(
            "Cantarell", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL
        )
        cr.set_font_size(8.0)
        cr.set_source_rgb(*theme.rgb(theme.TEXT_DIM))
        for fraction, label in axis_labels(self._config["history_seconds"]):
            extents = cr.text_extents(label)
            x = fraction * width
            if fraction >= 1.0:
                x -= extents.x_advance
            elif fraction > 0.0:
                x -= extents.x_advance / 2
            cr.move_to(x, 10)
            cr.show_text(label)

    @staticmethod
    def _rounded_rect(cr, x, y, width, height, radius) -> None:
        from math import pi

        cr.new_sub_path()
        cr.arc(x + width - radius, y + radius, radius, -pi / 2, 0)
        cr.arc(x + width - radius, y + height - radius, radius, 0, pi / 2)
        cr.arc(x + radius, y + height - radius, radius, pi / 2, pi)
        cr.arc(x + radius, y + radius, radius, pi, 3 * pi / 2)
        cr.close_path()

    # -- interaction ---------------------------------------------------------

    def _on_button_press(self, _widget, event) -> bool:
        if event.button == 1:
            # No titlebar to grab, so the whole surface is the drag handle.
            self.begin_move_drag(
                event.button, int(event.x_root), int(event.y_root), event.time
            )
            return True
        if event.button == 3:
            self._show_menu(event)
            return True
        return False

    def _show_menu(self, event) -> None:
        menu = Gtk.Menu()
        label = "Resume" if self.paused else "Pause"
        pause_item = Gtk.MenuItem(label=label)
        pause_item.connect("activate", lambda _i: self.toggle_pause())
        menu.append(pause_item)

        quit_item = Gtk.MenuItem(label="Quit")
        quit_item.connect("activate", lambda _i: Gtk.main_quit())
        menu.append(quit_item)

        menu.show_all()
        menu.popup_at_pointer(event)

    def _on_configure(self, _widget, _event) -> bool:
        # Debounced: a drag emits a configure-event per motion frame, and
        # writing the config file on each one would thrash the disk.
        #
        # The position is captured now, while the window is still live,
        # rather than re-queried when the debounce timer fires. By then the
        # window may already be destroyed (e.g. "drag, then quit from the
        # context menu within 500ms"), and get_position() on a destroyed
        # Gtk.Window silently returns (0, 0) instead of raising — which
        # would otherwise write the wrong coordinates to the config file.
        self._pending_position = self.get_position()
        if self._save_timer is not None:
            GLib.source_remove(self._save_timer)
        self._save_timer = GLib.timeout_add(SAVE_DEBOUNCE_MS, self._save_position)
        return False

    def _save_position(self) -> bool:
        self._save_timer = None
        if self._on_move is not None and self._pending_position is not None:
            self._on_move(*self._pending_position)
        return False

    def _on_destroy(self, _widget) -> None:
        # Flush, don't cancel: if a debounced save is still pending here
        # (e.g. "drag, then quit from the context menu within 500ms"), the
        # new position has already been captured in _pending_position, and
        # discarding it would silently lose the drag -- which defeats
        # acceptance criterion 5 (position restored after quit/relaunch),
        # just via a different bug than the (0, 0) one this debounce was
        # originally built to avoid. _save_position touches no GTK state --
        # it only forwards the already-captured coordinates to the on_move
        # callback -- so calling it directly during teardown is safe.
        if self._save_timer is not None:
            GLib.source_remove(self._save_timer)
            self._save_timer = None
            self._save_position()
