"""Application wiring: collectors to history to window, on one timer."""

import logging
import sys

from .collectors.base import GAP_TEXT, Sample
from .collectors.cpu import CpuCollector
from .collectors.disk import DiskCollector
from .collectors.memory import MemoryCollector
from .collectors.nvidia import make_gpu_collector
from .collectors.nvme import NvmeTempCollector
from .config import default_path, load, save
from .history import History, capacity_for
from .storage_block import storage_rows

log = logging.getLogger(__name__)

HEADER_KEYS = ("gpu.temp", "gpu.power", "gpu.clock_sm")


class CollectorRunner:
    """Polls collectors, converting a failure into gaps for that collector.

    Remembers the keys each collector last produced, so a collector that
    starts failing degrades its own series to a visible gap instead of
    silently vanishing from the chart stack.
    """

    def __init__(self, collectors) -> None:
        self._collectors = list(collectors)
        self._keys: dict[int, list[str]] = {}

    def poll(self) -> list[Sample]:
        out: list[Sample] = []
        for index, collector in enumerate(self._collectors):
            try:
                samples = collector.read()
            except Exception as exc:
                log.warning("collector %s failed: %s", type(collector).__name__, exc)
                out += [
                    Sample(key, None, 0.0, "", GAP_TEXT)
                    for key in self._keys.get(index, ())
                ]
                continue
            self._keys[index] = [s.key for s in samples]
            out += samples
        return out


def header_text(prefix: str, samples) -> str:
    """Device name followed by the non-charted GPU readings, space separated.

    The SSD temperature is not part of the header: acceptance criterion 3
    lists only GPU name, temperature, power and clock, and the SSD
    temperature belongs on the storage block's device line instead (see
    device_line below).
    """
    by_key = {s.key: s for s in samples}
    parts = [prefix]
    for key in HEADER_KEYS:
        sample = by_key.get(key)
        if sample is not None and sample.value is not None:
            parts.append(sample.text)
    return "   ".join(parts)


def device_line(device_text: str, samples) -> str:
    """The static SSD describe() string plus the live temperature reading.

    `device_text` (model + capacity) never changes after startup, but the
    temperature is a per-tick Sample like any other, so it is composed in
    here rather than baked into device_text once. Falls back to just
    `device_text` when the nvme.temp sample is missing or is itself a gap
    (sysfs path absent, or the collector failed this tick) -- per spec §8,
    the device line then omits the temperature but still renders.
    """
    by_key = {s.key: s for s in samples}
    temp = by_key.get("nvme.temp")
    if temp is not None and temp.value is not None:
        return f"{device_text} {temp.text}" if device_text else temp.text
    return device_text


def apply_tick(samples, config, history, window, mounts, device_text, prefix):
    """Apply a tick's worth of samples to history and window (testable, no GTK).

    Handles the push/filter/header/storage/redraw work after runner.poll().
    Raises if window methods raise.
    """
    for sample in samples:
        if sample.key in config["charts"]:
            history.push(sample.key, sample.value)
            window.set_value(sample.key, sample.text, sample.maximum)
    window.set_header(header_text(prefix, samples))
    if config["show_storage_block"]:
        window.set_storage(storage_rows(samples, mounts), device_line(device_text, samples))
    window.redraw()


def build_collectors(config: dict):
    """Assemble the collector list.

    Returns (collectors, prefix, device_text, mounts), where `mounts` is
    DiskCollector's *filtered* survivor list -- not the raw config list --
    since both storage_rows() and the window_height calculation must agree
    with the collector about which mounts actually exist. A mount that is
    configured but absent must produce neither a rendered row nor reserved
    window pixels.
    """
    collectors = []
    prefix = "No GPU"

    gpu = make_gpu_collector(index=config["gpu_index"])
    if gpu is None:
        log.warning("no GPU backend available; running with CPU and RAM only")
    else:
        collectors.append(gpu)
        prefix = gpu.describe()

    collectors.append(CpuCollector())
    collectors.append(MemoryCollector())

    device_text = ""
    mounts: list[str] = []
    if config["show_storage_block"]:
        disk = DiskCollector(mounts=config["storage"]["mounts"])
        collectors.append(disk)
        mounts = disk.mounts
        nvme = NvmeTempCollector(device=config["storage"]["device"])
        collectors.append(nvme)
        device_text = nvme.describe()

    return collectors, prefix, device_text, mounts


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    argv = sys.argv[1:] if argv is None else argv

    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk

    from .window import WidgetWindow, window_height

    config_path = argv[0] if argv else None
    config = load(config_path)

    collectors, prefix, device_text, mounts = build_collectors(config)
    runner = CollectorRunner(collectors)

    capacity = capacity_for(config["history_seconds"], config["poll_interval_ms"])
    history = History(capacity)

    config["window"]["height"] = window_height(
        chart_count=len(config["charts"]),
        show_storage=config["show_storage_block"],
        mount_count=len(mounts),
    )

    def on_move(x: int, y: int) -> None:
        config["window"]["x"] = x
        config["window"]["y"] = y
        save(config_path or default_path(), config)

    window = WidgetWindow(config, history, capacity, on_move=on_move)
    window.set_storage([], device_text)

    def tick() -> bool:
        try:
            if window.paused:
                return True
            samples = runner.poll()
            apply_tick(samples, config, history, window, mounts, device_text, prefix)
            return True
        except Exception:
            log.exception("tick failed")
            return True

    tick()
    GLib.timeout_add(config["poll_interval_ms"], tick)

    window.connect("destroy", Gtk.main_quit)
    window.show_all()
    Gtk.main()
    return 0
