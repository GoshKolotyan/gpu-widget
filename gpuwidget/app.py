"""Application wiring: collectors to history to window, on one timer."""

import logging
import sys

from . import theme
from .collectors.base import GAP_TEXT, Sample
from .collectors.cpu import CpuCollector
from .collectors.disk import DiskCollector
from .collectors.memory import MemoryCollector
from .collectors.nvidia import make_gpu_collector
from .collectors.nvme import NvmeTempCollector
from .config import default_path, load, save
from .history import History, capacity_for
from .processes import VramProcesses
from .storage_block import storage_rows

log = logging.getLogger(__name__)

HEADER_KEYS = ("gpu.temp", "gpu.power", "gpu.clock_sm")
GPU_WARM_C = 80
GPU_HOT_C = 90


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


def short_gpu_name(name: str) -> str:
    """Drop vendor branding: 'NVIDIA GeForce RTX 3060' -> 'RTX 3060'."""
    return name.removeprefix("NVIDIA ").removeprefix("GeForce ")


def temp_color(celsius: float) -> str:
    if celsius >= GPU_HOT_C:
        return theme.WARN
    if celsius >= GPU_WARM_C:
        return theme.CAUTION
    return theme.TEXT


def header_readings(samples) -> list[tuple[str, str]]:
    """The non-charted GPU readings as (text, color), skipping gaps."""
    by_key = {s.key: s for s in samples}
    out = []
    for key in HEADER_KEYS:
        sample = by_key.get(key)
        if sample is not None and sample.value is not None:
            color = temp_color(sample.value) if key == "gpu.temp" else theme.TEXT
            out.append((sample.text, color))
    return out


def ssd_temp_text(samples) -> str:
    """The live SSD temperature, or nothing when it cannot be read."""
    for sample in samples:
        if sample.key == "nvme.temp" and sample.value is not None:
            return sample.text
    return ""


def track_processes(samples, gpu, vram) -> None:
    """Record this tick's per-process VRAM; any failure becomes a gap."""
    total = next((s.value for s in samples if s.key == "gpu.vram"), None)
    usage = None
    if total is not None:
        try:
            usage = gpu.processes()
        except Exception as exc:
            log.warning("per-process VRAM unavailable: %s", exc)
    vram.push(total, usage)


def apply_tick(samples, config, history, window, mounts, prefix):
    """Apply a tick's worth of samples to history and window (testable, no GTK).

    Handles the push/filter/header/storage/redraw work after runner.poll().
    Raises if window methods raise.
    """
    for sample in samples:
        if sample.key in config["charts"]:
            history.push(sample.key, sample.value)
            window.set_value(sample.key, sample.text, sample.maximum)
    window.set_header(prefix, header_readings(samples))
    if config["show_storage_block"]:
        window.set_storage(storage_rows(samples, mounts), ssd_temp_text(samples))
    window.redraw()


def build_collectors(config: dict):
    """Assemble the collector list.

    Returns (collectors, prefix, mounts), where `mounts` is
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
        prefix = short_gpu_name(gpu.describe())

    collectors.append(CpuCollector())
    collectors.append(MemoryCollector())

    mounts: list[str] = []
    if config["show_storage_block"]:
        disk = DiskCollector(mounts=config["storage"]["mounts"])
        collectors.append(disk)
        mounts = disk.mounts
        collectors.append(NvmeTempCollector(device=config["storage"]["device"]))

    return collectors, prefix, mounts


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    argv = sys.argv[1:] if argv is None else argv

    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk

    from .window import WidgetWindow, window_height

    config_path = argv[0] if argv else None
    config = load(config_path)

    collectors, prefix, mounts = build_collectors(config)
    runner = CollectorRunner(collectors)

    capacity = capacity_for(config["history_seconds"], config["poll_interval_ms"])
    history = History(capacity)

    gpu = next((c for c in collectors if hasattr(c, "processes")), None)
    vram = None
    if gpu is not None and "gpu.vram" in config["charts"]:
        vram = VramProcesses(capacity)

    config["window"]["height"] = window_height(
        chart_count=len(config["charts"]),
        show_storage=config["show_storage_block"],
        mount_count=len(mounts),
        show_processes=vram is not None,
    )

    def on_move(x: int, y: int) -> None:
        config["window"]["x"] = x
        config["window"]["y"] = y
        save(config_path or default_path(), config)

    window = WidgetWindow(config, history, capacity, on_move=on_move, vram=vram)

    def tick() -> bool:
        try:
            if window.paused:
                return True
            samples = runner.poll()
            if vram is not None:
                track_processes(samples, gpu, vram)
            apply_tick(samples, config, history, window, mounts, prefix)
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
