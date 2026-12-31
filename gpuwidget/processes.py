"""Per-process VRAM: readable names and a rolling, color-stable history.

Pure logic, no gi or cairo, so it tests without a display or a GPU.
"""

import os
from collections import deque
from dataclasses import dataclass

MAX_SLOTS = 3
MIN_GIB = 0.1
# A process must be clearly bigger to take another live one's color, or two
# similar processes would swap colors on every small change.
EVICT_RATIO = 1.25

# Only these arguments are ever shown: a command line can hold secrets.
HINT_ARGS = (
    "config", "cfg", "config-name", "config-file", "checkpoint", "ckpt",
    "exp", "experiment", "run-name", "name", "model",
)
CONFIG_EXTENSIONS = (".yaml", ".yml", ".toml", ".json")
# Folders that say nothing about which project a script belongs to.
GENERIC_DIRS = {"scripts", "script", "src", "bin", "tools", "code", "examples"}
PYTHON_VALUE_OPTIONS = {"-W", "-X"}


def _project_dir(directory: str) -> str:
    while os.path.basename(directory).lower() in GENERIC_DIRS:
        directory = os.path.dirname(directory)
    return os.path.basename(directory)


def _split_python(args: list[str]) -> tuple[str, bool, list[str]]:
    """Return (program, is_script_path, program arguments)."""
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "-m" and index + 1 < len(args):
            return args[index + 1], False, args[index + 2:]
        if arg == "-c":
            return "python -c", False, []
        if arg in PYTHON_VALUE_OPTIONS:
            index += 2
        elif arg.startswith("-"):
            index += 1
        else:
            return arg, True, args[index + 1:]
    return "python", False, []


def _hint(args: list[str]) -> str:
    """The config, checkpoint or run name that sets this run apart."""
    found: dict[str, str] = {}
    for index, arg in enumerate(args):
        if not arg.startswith("-"):
            if arg.endswith(CONFIG_EXTENSIONS):
                found.setdefault("config", arg)
            continue
        key, has_value, value = arg.lstrip("-").partition("=")
        if not has_value and index + 1 < len(args):
            following = args[index + 1]
            value = "" if following.startswith("-") else following
        if value:
            found.setdefault(key.replace("_", "-"), value)
    for key in HINT_ARGS:
        if key in found:
            return os.path.basename(found[key].rstrip("/"))
    return ""


def label_for(cmdline: list[str], cwd: str = "") -> str:
    """'folder/script.py · config.yaml' from a command line."""
    if not cmdline or not cmdline[0]:
        return ""
    program, is_path, args = os.path.basename(cmdline[0]), False, cmdline[1:]
    if program.startswith("python"):
        program, is_path, args = _split_python(args)
    directory = cwd
    if is_path:
        directory = os.path.dirname(os.path.normpath(os.path.join(cwd, program)))
        program = os.path.basename(program)
    folder = _project_dir(directory)
    label = f"{folder}/{program}" if folder else program
    hint = _hint(args)
    return f"{label} · {hint}" if hint else label


def read_label(pid: int, proc: str = "/proc") -> str:
    """Name a live process, degrading to its PID when /proc is unreadable."""
    base = os.path.join(proc, str(pid))
    try:
        with open(os.path.join(base, "cmdline"), "rb") as handle:
            raw = handle.read().decode(errors="replace")
    except OSError:
        raw = ""
    try:
        cwd = os.readlink(os.path.join(base, "cwd"))
    except OSError:
        cwd = ""
    return label_for(raw.rstrip("\0").split("\0"), cwd) or f"PID {pid}"


@dataclass(frozen=True)
class Layer:
    slot: int | None  # None is the shared "other" layer
    label: str
    values: list  # GiB per tick; None where the reading failed
    alive: bool


class VramProcesses:
    """Rolling split of VRAM into a few named processes plus "other"."""

    def __init__(self, capacity: int, labeler=read_label) -> None:
        self._ticks: deque = deque(maxlen=capacity)
        self._labeler = labeler
        self._labels: dict[int, str] = {}
        self._slots: list[int | None] = [None] * MAX_SLOTS
        self._live: dict[int, float] = {}

    def push(self, total: float | None, usage: dict[int, float] | None) -> None:
        """Record one tick. A failed reading (None) becomes a visible gap."""
        if total is None or usage is None:
            self._ticks.append(None)
        else:
            self._live = dict(usage)
            self._ticks.append((total, self._live))
        self._release_forgotten()
        self._assign()

    def _release_forgotten(self) -> None:
        seen = {pid for tick in self._ticks if tick for pid in tick[1]}
        seen |= self._live.keys()
        self._slots = [pid if pid in seen else None for pid in self._slots]
        self._labels = {p: l for p, l in self._labels.items() if p in seen}

    def _assign(self) -> None:
        for pid, gib in sorted(self._live.items(), key=lambda item: -item[1]):
            if pid in self._slots or gib < MIN_GIB:
                continue
            slot = self._slot_for(gib)
            if slot is None:
                break
            self._slots[slot] = pid
            if pid not in self._labels:
                self._labels[pid] = self._labeler(pid)

    def _slot_for(self, gib: float) -> int | None:
        if None in self._slots:
            return self._slots.index(None)
        # Exited processes have no live usage, so they are replaced first.
        slot = min(
            range(MAX_SLOTS), key=lambda i: self._live.get(self._slots[i], 0.0)
        )
        smallest = self._live.get(self._slots[slot], 0.0)
        return slot if gib > smallest * EVICT_RATIO else None

    def layers(self) -> list[Layer]:
        """Named layers in slot order, then "other". Empty if none are named."""
        shown = [(i, pid) for i, pid in enumerate(self._slots) if pid is not None]
        if not shown:
            return []
        names = [self._labels[pid] for _, pid in shown]
        out = [
            Layer(
                slot,
                f"{name} · {pid}" if names.count(name) > 1 else name,
                [None if t is None else t[1].get(pid, 0.0) for t in self._ticks],
                pid in self._live,
            )
            for (slot, pid), name in zip(shown, names)
        ]
        other = [
            None if t is None
            else max(0.0, t[0] - sum(t[1].get(pid, 0.0) for _, pid in shown))
            for t in self._ticks
        ]
        return out + [Layer(None, "other", other, True)]
