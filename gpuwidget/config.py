"""Configuration load and save.

A broken config must never stop the widget. An unparseable file falls back
wholesale; a single invalid field falls back alone so the rest of the
user's settings survive.
"""

import copy
import json
import logging
import os

log = logging.getLogger(__name__)

DEFAULTS = {
    "poll_interval_ms": 1000,
    "history_seconds": 120,
    "window": {"x": None, "y": None, "width": 420, "height": 400},
    "opacity": 0.88,
    "gpu_index": 0,
    "charts": ["gpu.util", "gpu.vram", "cpu.util", "mem.used"],
    "show_storage_block": True,
    "storage": {"mounts": ["/"], "device": "nvme0n1"},
}


def default_path() -> str:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "gpu-widget", "config.json")


def _positive_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _valid(key: str, value) -> bool:
    if key == "poll_interval_ms":
        return _positive_int(value)
    if key == "history_seconds":
        return _positive_int(value)
    if key == "opacity":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and 0.0 < float(value) <= 1.0
    if key == "gpu_index":
        return isinstance(value, int) and not isinstance(value, bool) and value >= 0
    if key == "charts":
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    if key == "show_storage_block":
        return isinstance(value, bool)
    if key == "window":
        return isinstance(value, dict)
    if key == "storage":
        return isinstance(value, dict)
    return False


def _merge_window(target: dict, raw: dict) -> None:
    for key in ("x", "y"):
        value = raw.get(key)
        if value is None or (isinstance(value, int) and not isinstance(value, bool)):
            target[key] = value
    for key in ("width", "height"):
        if _positive_int(raw.get(key)):
            target[key] = raw[key]


def _merge_storage(target: dict, raw: dict) -> None:
    mounts = raw.get("mounts")
    if isinstance(mounts, list) and all(isinstance(m, str) for m in mounts):
        target["mounts"] = mounts
    device = raw.get("device")
    if isinstance(device, str) and device:
        target["device"] = device


def load(path: str | None = None) -> dict:
    """Return a complete config, repairing or creating the file as needed."""
    path = path or default_path()
    config = copy.deepcopy(DEFAULTS)

    try:
        with open(path) as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        save(path, config)
        return config
    except (json.JSONDecodeError, OSError) as exc:
        log.warning("config at %s unreadable (%s); using defaults", path, exc)
        save(path, config)
        return config

    if not isinstance(raw, dict):
        log.warning("config at %s is not an object; using defaults", path)
        save(path, config)
        return config

    for key, value in raw.items():
        if key not in DEFAULTS:
            log.warning("ignoring unknown config key %r", key)
            continue
        if not _valid(key, value):
            log.warning("ignoring invalid value for %r: %r", key, value)
            continue
        if key == "window":
            _merge_window(config["window"], value)
        elif key == "storage":
            _merge_storage(config["storage"], value)
        else:
            config[key] = value

    save(path, config)
    return config


def save(path: str, config: dict) -> None:
    """Write the config, creating parent directories as needed."""
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w") as handle:
        json.dump(config, handle, indent=2)
        handle.write("\n")
