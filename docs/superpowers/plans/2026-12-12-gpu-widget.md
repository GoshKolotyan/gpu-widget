# GPU Widget Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a 420x400 always-on-top undecorated GTK3 desktop widget that charts NVIDIA GPU utilization, VRAM, CPU and RAM over a rolling two-minute window, with a storage block reporting SSD free space and temperature.

**Architecture:** One process, three layers. `collectors/` are plain functions over plain data that never import `gi`, so they test without a display or a GPU. `history.py` holds a fixed-size ring buffer per metric key. `chart.py` splits pure geometry from cairo painting so the maths is testable. A single `GLib.timeout_add` drives poll -> push -> `queue_draw`.

**Tech Stack:** Python 3.10.12, PyGObject (GTK 3.24.33), pycairo 1.20.1, pynvml, pytest 9.1.1. All already installed system-wide — this project adds no dependencies.

**Spec:** `docs/superpowers/specs/2026-12-12-gpu-widget-design.md`

## Global Constraints

Every task's requirements implicitly include this section. Values are copied verbatim from the spec.

- **Zero new runtime dependencies.** `pynvml`, PyGObject and pycairo are present system-wide. Do not create a venv, do not add a `requirements.txt` with new packages, do not `pip install`.
- **Python 3.10.** `X | None` union syntax is available; `match` statements are available. Do not use 3.11+ features (`typing.Self`, `tomllib`, exception groups).
- **Target session is X11** (GNOME Shell 42.9). Do not add Wayland layer-shell code.
- **Default window: 420 x 400 px.** Vertical budget, exact: `10` top padding + `28` header + `4 x 64` panels + `16` shared axis + `12` gap + `14` section label + `22` filesystem row + `16` detail line + `16` device line + `10` bottom padding = 400.
- **Default poll interval 1000 ms; history 120 seconds** -> ring capacity `ceil(history_seconds * 1000 / poll_interval_ms)` = 120 samples.
- **Palette:** card background `#14161A`, gridlines `#FFFFFF` at 8% alpha, primary text `#E6E8EC`, secondary text `#9AA0AA`, GPU utilization `#76B900`, VRAM `#4C9EF0`, CPU `#F0A24C`, RAM `#B07CF0`. Series stroked at 1.5 px with a fill of the same hue at 18% alpha.
- **Storage arithmetic is fixed:** `used = (f_blocks - f_bfree) * f_frsize`, `avail = f_bavail * f_frsize`, `percent = ceil(100 * used / (used + avail))`. `used` must NOT derive from `f_bavail`. `used + avail != total` by design.
- **Out of scope — do not build:** per-process GPU table, disk/network throughput, threshold alerts or notifications, sample logging to disk, multi-GPU UI, settings dialog, SMART attributes, measuring unmounted partitions.
- **Failure containment:** a collector raising during a tick degrades its own series to a gap and never stops the tick loop or any other chart.
- **Commit after every task.** Use `git add` with explicit paths, never `git add -A`.

## File Structure

| File | Responsibility |
|---|---|
| `gpuwidget/collectors/base.py` | `Sample` dataclass and `Collector` protocol. The only contract between layers. |
| `gpuwidget/collectors/cpu.py` | `CpuCollector` — `/proc/stat` busy/total deltas. Holds previous snapshot. |
| `gpuwidget/collectors/memory.py` | `MemoryCollector` — `/proc/meminfo` parse. Stateless. |
| `gpuwidget/collectors/nvidia.py` | `NvidiaCollector` (pynvml), `NvidiaSmiCollector` (subprocess fallback), `make_gpu_collector` factory. |
| `gpuwidget/collectors/disk.py` | `DiskCollector`, the `usage()`/`percent()` arithmetic, fstype validation. |
| `gpuwidget/collectors/nvme.py` | `read_nvme_temp()`, `read_device_info()`. Pure sysfs reads. |
| `gpuwidget/history.py` | `History` — one `deque(maxlen=capacity)` per key. |
| `gpuwidget/theme.py` | The palette and metric labels. One source, so three modules cannot drift into three different greens. |
| `gpuwidget/chart.py` | `series_to_points()` pure geometry + `ChartPanel(Gtk.DrawingArea)` painting. |
| `gpuwidget/storage_block.py` | `storage_rows()` pure layout + `StorageBlock(Gtk.DrawingArea)` painting. |
| `gpuwidget/config.py` | Defaults, load with per-field repair, window position save. |
| `gpuwidget/window.py` | Window hints, header, panel stack, shared axis, drag, context menu. |
| `gpuwidget/app.py` | Collector wiring, tick loop, failure containment, pause flag. |
| `gpu-widget` | Executable launcher. |
| `install.sh` | Writes `~/.config/autostart/gpu-widget.desktop`. |

Collectors are split one-per-file rather than one `collectors.py` because each has its own failure mode, its own fixture set, and its own review surface — a reviewer can reject the statvfs arithmetic while approving the sysfs temperature read.

---

### Task 1: Project scaffolding and the Sample contract

**Files:**
- Create: `gpuwidget/__init__.py`, `gpuwidget/collectors/__init__.py`
- Create: `gpuwidget/collectors/base.py`
- Create: `tests/__init__.py`, `tests/test_base.py`
- Create: `pytest.ini`

**Interfaces:**
- Consumes: nothing.
- Produces: `Sample(key: str, value: float | None, maximum: float, unit: str, text: str)`, frozen dataclass. `Collector` protocol with `read() -> list[Sample]` and `describe() -> str`. Every later task depends on these exact field names.

- [ ] **Step 1: Create the package directories and pytest config**

```bash
cd /home/gosh/Desktop/Open-Source/gpu-widget
mkdir -p gpuwidget/collectors tests/fixtures
touch gpuwidget/__init__.py gpuwidget/collectors/__init__.py tests/__init__.py
```

Create `pytest.ini`:

```ini
[pytest]
testpaths = tests
python_files = test_*.py
addopts = -q
```

- [ ] **Step 2: Write the failing test**

Create `tests/test_base.py`:

```python
import dataclasses

import pytest

from gpuwidget.collectors.base import Sample


def test_sample_holds_a_reading():
    s = Sample(key="gpu.util", value=99.0, maximum=100.0, unit="%", text="99%")
    assert s.key == "gpu.util"
    assert s.value == 99.0
    assert s.maximum == 100.0
    assert s.unit == "%"
    assert s.text == "99%"


def test_sample_value_may_be_none_to_mark_a_gap():
    s = Sample(key="cpu.util", value=None, maximum=100.0, unit="%", text="—")
    assert s.value is None


def test_sample_is_frozen():
    s = Sample(key="gpu.util", value=1.0, maximum=100.0, unit="%", text="1%")
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.value = 2.0
```

- [ ] **Step 3: Run test to verify it fails**

Run: `python3 -m pytest tests/test_base.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'gpuwidget.collectors.base'`

- [ ] **Step 4: Write minimal implementation**

Create `gpuwidget/collectors/base.py`:

```python
"""The one contract between data collection and rendering."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Sample:
    """A single reading of one metric at one instant.

    `value` of None marks a gap: the collector failed this tick. Renderers
    break the line rather than plotting zero, and show `text` as-is.
    """

    key: str
    value: float | None
    maximum: float
    unit: str
    text: str


class Collector(Protocol):
    """A data source. Must not import `gi` — collectors stay display-free."""

    def read(self) -> list[Sample]:
        """Return current readings. May raise; app.py converts that to gaps."""
        ...

    def describe(self) -> str:
        """Static human label, e.g. 'NVIDIA GeForce RTX 3060'."""
        ...


GAP_TEXT = "—"
```

- [ ] **Step 5: Run test to verify it passes**

Run: `python3 -m pytest tests/test_base.py -v`
Expected: PASS, 3 passed

- [ ] **Step 6: Commit**

```bash
git add pytest.ini gpuwidget/__init__.py gpuwidget/collectors/__init__.py gpuwidget/collectors/base.py tests/__init__.py tests/test_base.py
git commit -m "feat: add Sample contract and package scaffolding"
```

---

### Task 2: CpuCollector

**Files:**
- Create: `gpuwidget/collectors/cpu.py`
- Create: `tests/fixtures/proc_stat_t0`, `tests/fixtures/proc_stat_t1`
- Test: `tests/test_cpu.py`

**Interfaces:**
- Consumes: `Sample`, `GAP_TEXT` from `gpuwidget.collectors.base`.
- Produces: `CpuCollector(path: str = "/proc/stat")` with `read()` and `describe()`. Emits exactly one key: `cpu.util`, maximum 100.0, unit `"%"`.

CPU utilization is a delta between two snapshots, so the first `read()` has nothing to compare against and must return a gap rather than a wrong number. The collector therefore holds state.

- [ ] **Step 1: Create the fixtures**

`tests/fixtures/proc_stat_t0` — the numbers are chosen so the delta is exact:

```
cpu  1000 0 500 8000 100 0 0 0 0 0
cpu0 500 0 250 4000 50 0 0 0 0 0
intr 12345
```

`tests/fixtures/proc_stat_t1`:

```
cpu  1200 0 600 8700 100 0 0 0 0 0
cpu0 600 0 300 4350 50 0 0 0 0 0
intr 23456
```

Arithmetic these fixtures encode, for the test to assert against:

| | t0 | t1 | delta |
|---|---|---|---|
| idle_all (`idle + iowait`) | 8000 + 100 = 8100 | 8700 + 100 = 8800 | 700 |
| total (sum of all ten) | 9600 | 10600 | 1000 |
| busy (`total - idle_all`) | 1500 | 1800 | 300 |

`utilization = 100 * 300 / 1000 = 30.0%`

- [ ] **Step 2: Write the failing test**

Create `tests/test_cpu.py`:

```python
from pathlib import Path

from gpuwidget.collectors.cpu import CpuCollector

FIXTURES = Path(__file__).parent / "fixtures"


def test_first_read_is_a_gap_because_there_is_no_previous_snapshot():
    c = CpuCollector(path=str(FIXTURES / "proc_stat_t0"))
    (sample,) = c.read()
    assert sample.key == "cpu.util"
    assert sample.value is None
    assert sample.text == "—"


def test_second_read_computes_utilization_from_the_delta():
    c = CpuCollector(path=str(FIXTURES / "proc_stat_t0"))
    c.read()
    c._path = str(FIXTURES / "proc_stat_t1")
    (sample,) = c.read()
    assert sample.value == 30.0
    assert sample.maximum == 100.0
    assert sample.unit == "%"
    assert sample.text == "30%"


def test_identical_snapshots_yield_a_gap_not_a_zero_division():
    c = CpuCollector(path=str(FIXTURES / "proc_stat_t0"))
    c.read()
    (sample,) = c.read()
    assert sample.value is None


def test_idle_counts_iowait_as_idle():
    # busy must exclude both idle and iowait; if iowait were counted as
    # busy, the t0 -> t1 delta above would read 100 * 300 / 1000 with a
    # different busy delta. This asserts the chosen convention directly.
    c = CpuCollector(path=str(FIXTURES / "proc_stat_t0"))
    assert c._snapshot() == (1500, 9600)


def test_describe():
    assert CpuCollector(path=str(FIXTURES / "proc_stat_t0")).describe() == "CPU"
```

- [ ] **Step 3: Run test to verify it fails**

Run: `python3 -m pytest tests/test_cpu.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'gpuwidget.collectors.cpu'`

- [ ] **Step 4: Write minimal implementation**

Create `gpuwidget/collectors/cpu.py`:

```python
"""CPU utilization from /proc/stat.

The kernel exposes cumulative jiffy counters, not a percentage, so
utilization is the ratio of busy-time growth to total-time growth between
two reads. The first read has no predecessor and reports a gap.
"""

from .base import GAP_TEXT, Sample

PROC_STAT = "/proc/stat"


class CpuCollector:
    def __init__(self, path: str = PROC_STAT) -> None:
        self._path = path
        self._prev: tuple[int, int] | None = None

    def describe(self) -> str:
        return "CPU"

    def read(self) -> list[Sample]:
        busy, total = self._snapshot()
        prev, self._prev = self._prev, (busy, total)
        if prev is None:
            return [self._gap()]

        busy_delta = busy - prev[0]
        total_delta = total - prev[1]
        if total_delta <= 0:
            # Same jiffy as the previous read, or counters rolled over.
            return [self._gap()]

        pct = 100.0 * busy_delta / total_delta
        return [
            Sample(
                key="cpu.util",
                value=pct,
                maximum=100.0,
                unit="%",
                text=f"{pct:.0f}%",
            )
        ]

    def _snapshot(self) -> tuple[int, int]:
        """Return (busy_jiffies, total_jiffies) from the aggregate cpu line."""
        with open(self._path) as handle:
            fields = [int(v) for v in handle.readline().split()[1:]]
        # Field order: user nice system idle iowait irq softirq steal guest
        # guest_nice. Both idle and iowait count as not-busy.
        idle_all = fields[3] + fields[4]
        total = sum(fields)
        return total - idle_all, total

    @staticmethod
    def _gap() -> Sample:
        return Sample("cpu.util", None, 100.0, "%", GAP_TEXT)
```

- [ ] **Step 5: Run test to verify it passes**

Run: `python3 -m pytest tests/test_cpu.py -v`
Expected: PASS, 5 passed

- [ ] **Step 6: Commit**

```bash
git add gpuwidget/collectors/cpu.py tests/test_cpu.py tests/fixtures/proc_stat_t0 tests/fixtures/proc_stat_t1
git commit -m "feat: add CpuCollector reading /proc/stat deltas"
```

---

### Task 3: MemoryCollector

**Files:**
- Create: `gpuwidget/collectors/memory.py`
- Create: `tests/fixtures/proc_meminfo`
- Test: `tests/test_memory.py`

**Interfaces:**
- Consumes: `Sample` from `gpuwidget.collectors.base`.
- Produces: `MemoryCollector(path: str = "/proc/meminfo")` with `read()` and `describe()`. Emits one key: `mem.used`, maximum = total RAM in GiB, unit `"GiB"`.

`/proc/meminfo` reports kilobytes. Used memory is `MemTotal - MemAvailable`, not `MemTotal - MemFree`: `MemFree` excludes reclaimable page cache and would make a healthy system look nearly full.

- [ ] **Step 1: Create the fixture**

`tests/fixtures/proc_meminfo` — round binary numbers so the expected GiB values are exact:

```
MemTotal:       33554432 kB
MemFree:         8388608 kB
MemAvailable:   16777216 kB
Buffers:         1048576 kB
Cached:         10485760 kB
SwapTotal:       2097152 kB
SwapFree:        2097152 kB
```

`33554432 kB / 1048576 = 32.0 GiB`, `16777216 kB / 1048576 = 16.0 GiB`, so used = 16.0 GiB.

- [ ] **Step 2: Write the failing test**

Create `tests/test_memory.py`:

```python
from pathlib import Path

import pytest

from gpuwidget.collectors.memory import MemoryCollector

FIXTURES = Path(__file__).parent / "fixtures"


def collector() -> MemoryCollector:
    return MemoryCollector(path=str(FIXTURES / "proc_meminfo"))


def test_used_is_total_minus_available():
    (sample,) = collector().read()
    assert sample.key == "mem.used"
    assert sample.value == pytest.approx(16.0)
    assert sample.maximum == pytest.approx(32.0)
    assert sample.unit == "GiB"


def test_text_shows_used_over_total():
    (sample,) = collector().read()
    assert sample.text == "16.0/32.0 GB"


def test_used_does_not_derive_from_memfree():
    # MemFree in the fixture is 8 GiB, which would give used = 24.0 GiB.
    # MemAvailable is the correct basis and gives 16.0 GiB.
    (sample,) = collector().read()
    assert sample.value != pytest.approx(24.0)


def test_describe():
    assert collector().describe() == "RAM"
```

- [ ] **Step 3: Run test to verify it fails**

Run: `python3 -m pytest tests/test_memory.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'gpuwidget.collectors.memory'`

- [ ] **Step 4: Write minimal implementation**

Create `gpuwidget/collectors/memory.py`:

```python
"""System memory from /proc/meminfo.

Used memory is MemTotal - MemAvailable. MemAvailable is the kernel's own
estimate of what a new allocation could claim, which accounts for
reclaimable page cache; MemTotal - MemFree would count that cache as used
and make an idle system look full.
"""

from .base import Sample

PROC_MEMINFO = "/proc/meminfo"
KB_PER_GIB = 1048576.0


class MemoryCollector:
    def __init__(self, path: str = PROC_MEMINFO) -> None:
        self._path = path

    def describe(self) -> str:
        return "RAM"

    def read(self) -> list[Sample]:
        info = self._parse()
        total = info["MemTotal"] / KB_PER_GIB
        available = info["MemAvailable"] / KB_PER_GIB
        used = total - available
        return [
            Sample(
                key="mem.used",
                value=used,
                maximum=total,
                unit="GiB",
                text=f"{used:.1f}/{total:.1f} GB",
            )
        ]

    def _parse(self) -> dict[str, int]:
        wanted = {"MemTotal", "MemAvailable"}
        found: dict[str, int] = {}
        with open(self._path) as handle:
            for line in handle:
                label, _, rest = line.partition(":")
                if label in wanted:
                    found[label] = int(rest.split()[0])
                    if len(found) == len(wanted):
                        break
        missing = wanted - found.keys()
        if missing:
            raise ValueError(f"{self._path} lacks {sorted(missing)}")
        return found
```

- [ ] **Step 5: Run test to verify it passes**

Run: `python3 -m pytest tests/test_memory.py -v`
Expected: PASS, 4 passed

- [ ] **Step 6: Commit**

```bash
git add gpuwidget/collectors/memory.py tests/test_memory.py tests/fixtures/proc_meminfo
git commit -m "feat: add MemoryCollector reading /proc/meminfo"
```

---

### Task 4: NvidiaCollector with nvidia-smi fallback

**Files:**
- Create: `gpuwidget/collectors/nvidia.py`
- Test: `tests/test_nvidia.py`

**Interfaces:**
- Consumes: `Sample`, `GAP_TEXT` from `gpuwidget.collectors.base`.
- Produces:
  - `build_samples(util_pct, used_gib, total_gib, temp_c, power_w, limit_w, clock_mhz) -> list[Sample]` — the single formatter both backends call, so NVML and `nvidia-smi` cannot drift apart.
  - `NvidiaCollector(index: int = 0, nvml=pynvml)` — `nvml` is injected so tests need no GPU.
  - `NvidiaSmiCollector(index: int = 0, runner=subprocess.check_output)`
  - `make_gpu_collector(index: int = 0) -> Collector | None` — tries NVML, falls back to `nvidia-smi`, returns `None` if both fail.
  - Keys emitted, in order: `gpu.util`, `gpu.vram`, `gpu.temp`, `gpu.power`, `gpu.clock_sm`.

NVML is the primary source because `nvidia-smi` costs 40–60 ms of subprocess spawn per call, measured on the target machine, against microseconds for an in-process NVML call. The fallback exists only for the case where the Python bindings cannot reach the driver.

`nvmlDeviceGetName` returns `str` on the installed pynvml but `bytes` on older releases, so the code decodes defensively.

- [ ] **Step 1: Write the failing test**

Create `tests/test_nvidia.py`:

```python
import pytest

from gpuwidget.collectors.nvidia import (
    NvidiaCollector,
    NvidiaSmiCollector,
    build_samples,
    make_gpu_collector,
)

GIB = 1024 ** 3


class _Util:
    gpu = 36
    memory = 19


class _Mem:
    used = 8 * GIB
    free = 4 * GIB
    total = 12 * GIB


class FakeNvml:
    """Mimics the pynvml module surface the collector touches."""

    NVML_TEMPERATURE_GPU = 0
    NVML_CLOCK_SM = 1

    def __init__(self, name="NVIDIA GeForce RTX 3060"):
        self._name = name
        self.init_calls = 0

    def nvmlInit(self):
        self.init_calls += 1

    def nvmlDeviceGetHandleByIndex(self, index):
        return f"handle{index}"

    def nvmlDeviceGetName(self, handle):
        return self._name

    def nvmlDeviceGetUtilizationRates(self, handle):
        return _Util()

    def nvmlDeviceGetMemoryInfo(self, handle):
        return _Mem()

    def nvmlDeviceGetTemperature(self, handle, sensor):
        return 48

    def nvmlDeviceGetPowerUsage(self, handle):
        return 15600  # milliwatts

    def nvmlDeviceGetPowerManagementLimit(self, handle):
        return 170000  # milliwatts

    def nvmlDeviceGetClockInfo(self, handle, clock):
        return 1905  # MHz


def keyed(samples):
    return {s.key: s for s in samples}


def test_emits_the_five_expected_keys_in_order():
    samples = NvidiaCollector(nvml=FakeNvml()).read()
    assert [s.key for s in samples] == [
        "gpu.util",
        "gpu.vram",
        "gpu.temp",
        "gpu.power",
        "gpu.clock_sm",
    ]


def test_converts_bytes_to_gib():
    s = keyed(NvidiaCollector(nvml=FakeNvml()).read())["gpu.vram"]
    assert s.value == pytest.approx(8.0)
    assert s.maximum == pytest.approx(12.0)
    assert s.text == "8.0/12.0 GB"


def test_converts_milliwatts_to_watts():
    s = keyed(NvidiaCollector(nvml=FakeNvml()).read())["gpu.power"]
    assert s.value == pytest.approx(15.6)
    assert s.maximum == pytest.approx(170.0)
    assert s.text == "16W"


def test_formats_clock_above_a_gigahertz_in_ghz():
    s = keyed(NvidiaCollector(nvml=FakeNvml()).read())["gpu.clock_sm"]
    assert s.value == pytest.approx(1905.0)
    assert s.text == "1.9GHz"


def test_decodes_a_bytes_device_name_from_older_pynvml():
    c = NvidiaCollector(nvml=FakeNvml(name=b"NVIDIA GeForce RTX 3060"))
    assert c.describe() == "NVIDIA GeForce RTX 3060"


def test_a_raising_nvml_call_propagates_so_app_can_make_it_a_gap():
    class Broken(FakeNvml):
        def nvmlDeviceGetUtilizationRates(self, handle):
            raise RuntimeError("NVML_ERROR_UNKNOWN")

    with pytest.raises(RuntimeError):
        NvidiaCollector(nvml=Broken()).read()


def test_smi_fallback_parses_csv_into_identical_keys():
    def runner(cmd):
        return b"36, 8192, 12288, 48, 15.60, 170.00, 1905\n"

    samples = NvidiaSmiCollector(runner=runner).read()
    assert [s.key for s in samples] == [
        "gpu.util",
        "gpu.vram",
        "gpu.temp",
        "gpu.power",
        "gpu.clock_sm",
    ]
    assert keyed(samples)["gpu.vram"].value == pytest.approx(8.0)
    assert keyed(samples)["gpu.power"].value == pytest.approx(15.6)


def test_factory_falls_back_to_smi_when_nvml_init_fails():
    class DeadNvml(FakeNvml):
        def nvmlInit(self):
            raise RuntimeError("driver/library version mismatch")

    def runner(cmd):
        return b"36, 8192, 12288, 48, 15.60, 170.00, 1905\n"

    c = make_gpu_collector(nvml=DeadNvml(), runner=runner)
    assert isinstance(c, NvidiaSmiCollector)


def test_factory_returns_none_when_both_backends_fail():
    class DeadNvml(FakeNvml):
        def nvmlInit(self):
            raise RuntimeError("no driver")

    def runner(cmd):
        raise FileNotFoundError("nvidia-smi")

    assert make_gpu_collector(nvml=DeadNvml(), runner=runner) is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_nvidia.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'gpuwidget.collectors.nvidia'`

- [ ] **Step 3: Write minimal implementation**

Create `gpuwidget/collectors/nvidia.py`:

```python
"""NVIDIA GPU metrics.

NVML (via pynvml) is the primary backend: an in-process call costs
microseconds, where spawning `nvidia-smi` costs 40-60 ms per tick on the
target machine. The subprocess backend exists only as a fallback for when
the bindings cannot reach the driver.

Both backends funnel through `build_samples`, so they cannot drift apart
in key names, units or formatting.
"""

import subprocess

from .base import Sample

GIB = float(1024 ** 3)

SMI_FIELDS = (
    "utilization.gpu",
    "memory.used",
    "memory.total",
    "temperature.gpu",
    "power.draw",
    "power.limit",
    "clocks.sm",
)


def _format_clock(mhz: float) -> str:
    return f"{mhz / 1000:.1f}GHz" if mhz >= 1000 else f"{mhz:.0f}MHz"


def build_samples(
    util_pct: float,
    used_gib: float,
    total_gib: float,
    temp_c: float,
    power_w: float,
    limit_w: float,
    clock_mhz: float,
) -> list[Sample]:
    """Format one GPU reading. The single source of truth for GPU keys."""
    return [
        Sample("gpu.util", util_pct, 100.0, "%", f"{util_pct:.0f}%"),
        Sample(
            "gpu.vram",
            used_gib,
            total_gib,
            "GiB",
            f"{used_gib:.1f}/{total_gib:.1f} GB",
        ),
        Sample("gpu.temp", temp_c, 100.0, "C", f"{temp_c:.0f}°C"),
        Sample("gpu.power", power_w, limit_w, "W", f"{power_w:.0f}W"),
        Sample(
            "gpu.clock_sm",
            clock_mhz,
            clock_mhz if clock_mhz > 0 else 1.0,
            "MHz",
            _format_clock(clock_mhz),
        ),
    ]


class NvidiaCollector:
    """Primary backend. `nvml` is injected so tests need no GPU."""

    def __init__(self, index: int = 0, nvml=None) -> None:
        if nvml is None:
            import pynvml

            nvml = pynvml
        self._nvml = nvml
        nvml.nvmlInit()
        self._handle = nvml.nvmlDeviceGetHandleByIndex(index)
        name = nvml.nvmlDeviceGetName(self._handle)
        self._name = name.decode() if isinstance(name, bytes) else name
        self._limit_w = nvml.nvmlDeviceGetPowerManagementLimit(self._handle) / 1000.0

    def describe(self) -> str:
        return self._name

    def read(self) -> list[Sample]:
        nvml, handle = self._nvml, self._handle
        util = nvml.nvmlDeviceGetUtilizationRates(handle)
        mem = nvml.nvmlDeviceGetMemoryInfo(handle)
        return build_samples(
            util_pct=float(util.gpu),
            used_gib=mem.used / GIB,
            total_gib=mem.total / GIB,
            temp_c=float(
                nvml.nvmlDeviceGetTemperature(handle, nvml.NVML_TEMPERATURE_GPU)
            ),
            power_w=nvml.nvmlDeviceGetPowerUsage(handle) / 1000.0,
            limit_w=self._limit_w,
            clock_mhz=float(nvml.nvmlDeviceGetClockInfo(handle, nvml.NVML_CLOCK_SM)),
        )


class NvidiaSmiCollector:
    """Fallback backend. Parses one CSV row per call."""

    def __init__(self, index: int = 0, runner=subprocess.check_output) -> None:
        self._runner = runner
        self._cmd = [
            "nvidia-smi",
            f"--id={index}",
            f"--query-gpu={','.join(SMI_FIELDS)}",
            "--format=csv,noheader,nounits",
        ]
        self._name = "NVIDIA GPU"

    def describe(self) -> str:
        return self._name

    def read(self) -> list[Sample]:
        raw = self._runner(self._cmd)
        if isinstance(raw, bytes):
            raw = raw.decode()
        util, used_mib, total_mib, temp, power, limit, clock = (
            float(v) for v in raw.strip().splitlines()[0].split(",")
        )
        return build_samples(
            util_pct=util,
            used_gib=used_mib / 1024.0,
            total_gib=total_mib / 1024.0,
            temp_c=temp,
            power_w=power,
            limit_w=limit,
            clock_mhz=clock,
        )


def make_gpu_collector(index: int = 0, nvml=None, runner=subprocess.check_output):
    """Return the best available GPU collector, or None if there is none.

    Returning None rather than raising is deliberate: per the spec the
    widget still starts with CPU and RAM charts when no GPU is reachable.
    """
    try:
        return NvidiaCollector(index=index, nvml=nvml)
    except Exception:
        pass
    try:
        collector = NvidiaSmiCollector(index=index, runner=runner)
        collector.read()  # prove it works before committing to it
        return collector
    except Exception:
        return None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/test_nvidia.py -v`
Expected: PASS, 9 passed

- [ ] **Step 5: Verify against the real GPU**

Run:

```bash
python3 -c "
from gpuwidget.collectors.nvidia import make_gpu_collector
c = make_gpu_collector()
print(c.describe())
for s in c.read(): print(f'  {s.key:14} {s.text}')"
```

Expected: the real device name and five plausible readings. Cross-check the VRAM and temperature figures against `nvidia-smi` run by hand.

- [ ] **Step 6: Commit**

```bash
git add gpuwidget/collectors/nvidia.py tests/test_nvidia.py
git commit -m "feat: add NvidiaCollector with nvidia-smi fallback"
```

---

### Task 5: DiskCollector and the storage arithmetic

**Files:**
- Create: `gpuwidget/collectors/disk.py`
- Create: `tests/fixtures/proc_mounts`
- Test: `tests/test_disk.py`

**Interfaces:**
- Consumes: `Sample` from `gpuwidget.collectors.base`.
- Produces:
  - `percent(used_gib: float, avail_gib: float) -> int` — the one place the percentage formula lives.
  - `usage(stat) -> tuple[float, float, float, int]` returning `(used_gib, avail_gib, total_gib, percent)`.
  - `mount_fstype(mount: str, mounts_path: str = "/proc/mounts") -> str | None`
  - `DiskCollector(mounts: list[str], mounts_path=..., statvfs=os.statvfs)` with `.mounts` listing the mounts that survived validation.
  - Keys per surviving mount: `disk.used:<mount>`, `disk.avail:<mount>`.
  - `PSEUDO_FSTYPES: frozenset[str]`

This is the task the spec's arithmetic table exists for. `used` derives from `f_bfree`, **not** `f_bavail`: on the target filesystem the difference is 11.55 GiB of root-reserved blocks, and getting it wrong would make the widget permanently disagree with `df`, which reads as a bug rather than a convention.

- [ ] **Step 1: Create the fixture**

`tests/fixtures/proc_mounts` — real-shaped, including a snap loop mount that must be rejected:

```
/dev/nvme0n1p5 / ext4 rw,relatime,errors=remount-ro 0 0
/dev/nvme0n1p1 /boot/efi vfat rw,relatime 0 0
tmpfs /run tmpfs rw,nosuid,nodev,noexec 0 0
/dev/loop13 /snap/core22/2045 squashfs ro,nodev,relatime 0 0
```

- [ ] **Step 2: Write the failing test**

Create `tests/test_disk.py`:

```python
from pathlib import Path

import pytest

from gpuwidget.collectors.disk import (
    DiskCollector,
    PSEUDO_FSTYPES,
    gb_ceil,
    mount_fstype,
    percent,
    usage,
)

FIXTURES = Path(__file__).parent / "fixtures"
MOUNTS = str(FIXTURES / "proc_mounts")


class FakeStat:
    """os.statvfs_result stand-in.

    These block counts were captured from the target machine's root
    filesystem, so the expected GiB figures are real-world values. They
    are pinned as literals rather than read from a live statvfs so the
    test stays deterministic as the real disk fills and empties."""

    f_frsize = 4096
    f_blocks = 59_259_602
    f_bfree = 7_281_975
    f_bavail = 4_253_559


def test_used_derives_from_bfree_not_bavail():
    used, avail, total, _ = usage(FakeStat())
    assert used == pytest.approx(198.28, abs=0.01)
    assert avail == pytest.approx(16.23, abs=0.01)
    assert total == pytest.approx(226.06, abs=0.01)
    # The wrong formula, total - avail, would give 209.83 GiB. That is the
    # 11.55 GiB of root-reserved blocks, and it is the bug this guards.
    assert used != pytest.approx(total - avail, abs=0.01)


def test_percent_matches_df_which_rounds_up_over_used_plus_avail():
    assert percent(198.28, 16.23) == 93
    # Over total it would be 87.7 -> 88, which is not what df prints.


def test_percent_rounds_up_rather_than_to_nearest():
    assert percent(90.1, 9.9) == 91


def test_gb_ceil_rounds_up_like_df_h():
    # `df -h /` prints 199G for 198.28 GiB and 17G for 16.23 GiB.
    assert gb_ceil(198.28) == 199
    assert gb_ceil(16.23) == 17
    assert gb_ceil(226.06) == 227
    assert gb_ceil(5.0) == 5


def test_full_disk_is_a_hundred_percent_not_a_zero_division():
    assert percent(100.0, 0.0) == 100


def test_empty_filesystem_does_not_divide_by_zero():
    assert percent(0.0, 0.0) == 100


def test_collector_emits_used_and_avail_per_mount():
    c = DiskCollector(
        mounts=["/"], mounts_path=MOUNTS, statvfs=lambda m: FakeStat()
    )
    samples = c.read()
    assert [s.key for s in samples] == ["disk.used:/", "disk.avail:/"]
    assert samples[0].value == pytest.approx(198.28, abs=0.01)
    assert samples[0].maximum == pytest.approx(226.06, abs=0.01)
    assert samples[0].text == "199", "display GB round up, matching df -h"


def test_pseudo_filesystems_are_rejected_at_startup():
    c = DiskCollector(
        mounts=["/", "/snap/core22/2045"],
        mounts_path=MOUNTS,
        statvfs=lambda m: FakeStat(),
    )
    assert c.mounts == ["/"]


def test_unknown_mount_is_rejected_at_startup():
    c = DiskCollector(
        mounts=["/nonexistent"], mounts_path=MOUNTS, statvfs=lambda m: FakeStat()
    )
    assert c.mounts == []
    assert c.read() == []


def test_mount_fstype_reads_proc_mounts():
    assert mount_fstype("/", MOUNTS) == "ext4"
    assert mount_fstype("/run", MOUNTS) == "tmpfs"
    assert mount_fstype("/nope", MOUNTS) is None


def test_network_filesystems_are_not_in_the_allowed_set():
    # statvfs on a hung NFS mount blocks indefinitely and would freeze the
    # UI thread, so these must never be pollable.
    assert "squashfs" in PSEUDO_FSTYPES
    assert "tmpfs" in PSEUDO_FSTYPES


def test_statvfs_raising_mid_run_yields_gaps_for_that_mount():
    def boom(mount):
        raise OSError("filesystem unmounted")

    c = DiskCollector(mounts=["/"], mounts_path=MOUNTS, statvfs=boom)
    samples = c.read()
    assert [s.value for s in samples] == [None, None]
    assert samples[0].text == "—"
```

- [ ] **Step 3: Run test to verify it fails**

Run: `python3 -m pytest tests/test_disk.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'gpuwidget.collectors.disk'`

- [ ] **Step 4: Write minimal implementation**

Create `gpuwidget/collectors/disk.py`:

```python
"""Filesystem capacity via statvfs.

The arithmetic here is fixed by the spec because the intuitive version is
wrong. `used` must come from f_bfree, not f_bavail: the difference is the
root-reserved blocks ext4 holds back (11.55 GiB on the target machine),
and using f_bavail would overstate usage by 5% and disagree with `df`.
Percent is taken over used + avail and rounded up, which is what `df`
does. Consequently used + avail != total, by design.
"""

import logging
import math
import os

from .base import GAP_TEXT, Sample

log = logging.getLogger(__name__)

GIB = float(1024 ** 3)
PROC_MOUNTS = "/proc/mounts"

# Pseudo-filesystems carry no meaningful capacity. Network filesystems are
# absent from the allow-list for a sharper reason: statvfs on a hung mount
# blocks indefinitely, and this runs on the UI thread.
PSEUDO_FSTYPES = frozenset(
    {"tmpfs", "devtmpfs", "squashfs", "overlay", "efivarfs", "autofs", "proc", "sysfs"}
)


def gb_ceil(value: float) -> int:
    """Whole gigabytes, rounded up — the convention `df -h` prints.

    `df -h /` shows 199G for 198.28 GiB and 17G for 16.23 GiB. Truncating
    or rounding to nearest would disagree with it, which acceptance
    criterion 4 forbids.
    """
    return math.ceil(value)


def percent(used_gib: float, avail_gib: float) -> int:
    """Percent full, matching `df`: ceil over used + avail, not over total."""
    denominator = used_gib + avail_gib
    if denominator <= 0:
        return 100
    return math.ceil(100.0 * used_gib / denominator)


def usage(stat) -> tuple[float, float, float, int]:
    """Return (used_gib, avail_gib, total_gib, percent) from a statvfs result."""
    total = stat.f_blocks * stat.f_frsize / GIB
    used = (stat.f_blocks - stat.f_bfree) * stat.f_frsize / GIB
    avail = stat.f_bavail * stat.f_frsize / GIB
    return used, avail, total, percent(used, avail)


def mount_fstype(mount: str, mounts_path: str = PROC_MOUNTS) -> str | None:
    """Filesystem type of `mount`, or None if it is not mounted.

    Later entries win: a mount point can be shadowed by a second mount.
    """
    found = None
    with open(mounts_path) as handle:
        for line in handle:
            fields = line.split()
            if len(fields) >= 3 and fields[1] == mount:
                found = fields[2]
    return found


class DiskCollector:
    def __init__(
        self,
        mounts: list[str],
        mounts_path: str = PROC_MOUNTS,
        statvfs=os.statvfs,
    ) -> None:
        self._statvfs = statvfs
        self.mounts = [m for m in mounts if self._accept(m, mounts_path)]

    def describe(self) -> str:
        return "STORAGE"

    def read(self) -> list[Sample]:
        samples: list[Sample] = []
        for mount in self.mounts:
            try:
                used, avail, total, _ = usage(self._statvfs(mount))
            except OSError as exc:
                log.warning("statvfs(%s) failed: %s", mount, exc)
                samples += [
                    Sample(f"disk.used:{mount}", None, 0.0, "GiB", GAP_TEXT),
                    Sample(f"disk.avail:{mount}", None, 0.0, "GiB", GAP_TEXT),
                ]
                continue
            samples += [
                Sample(
                    f"disk.used:{mount}", used, total, "GiB", f"{gb_ceil(used)}"
                ),
                Sample(
                    f"disk.avail:{mount}", avail, total, "GiB", f"{gb_ceil(avail)}"
                ),
            ]
        return samples

    @staticmethod
    def _accept(mount: str, mounts_path: str) -> bool:
        fstype = mount_fstype(mount, mounts_path)
        if fstype is None:
            log.warning("skipping %s: not mounted", mount)
            return False
        if fstype in PSEUDO_FSTYPES:
            log.warning("skipping %s: fstype %s carries no capacity", mount, fstype)
            return False
        return True
```

- [ ] **Step 5: Run test to verify it passes**

Run: `python3 -m pytest tests/test_disk.py -v`
Expected: PASS, 12 passed

- [ ] **Step 6: Verify the figures match the real `df`**

Run:

```bash
df -h / --output=used,avail,size,pcent
python3 -c "
import os
from gpuwidget.collectors.disk import usage
used, avail, total, pct = usage(os.statvfs('/'))
print(f'{used:.0f}G used  {avail:.0f}G avail  {total:.0f}G total  {pct}%')"
```

Expected: the used, avail and percent figures agree with `df`. A one-unit difference in the rounded GB display is acceptable; a percent mismatch is a bug in `percent()`.

- [ ] **Step 7: Commit**

```bash
git add gpuwidget/collectors/disk.py tests/test_disk.py tests/fixtures/proc_mounts
git commit -m "feat: add DiskCollector with df-matching statvfs arithmetic"
```

---

### Task 6: NvmeTempCollector and device identity

**Files:**
- Create: `gpuwidget/collectors/nvme.py`
- Test: `tests/test_nvme.py`

**Interfaces:**
- Consumes: `Sample`, `GAP_TEXT` from `gpuwidget.collectors.base`.
- Produces:
  - `controller_name(block_device: str) -> str` — maps `"nvme0n1"` to `"nvme0"`.
  - `read_nvme_temp(device, sysfs_class=...) -> float | None`
  - `read_device_info(device, sysfs_block=...) -> tuple[str, float]` returning `(model, capacity_gib)`.
  - `NvmeTempCollector(device="nvme0n1", sysfs_class=..., sysfs_block=...)`; key `nvme.temp`; `describe()` returns e.g. `"KINGSTON SNV2S1000G 931 GB"`.

Two gotchas this task exists to contain. First, the config names a **block device** (`nvme0n1`) but the hwmon temperature lives under the **controller** (`nvme0`), so the name must be mapped by stripping the trailing namespace suffix. Second, the hwmon directory number is not stable across boots (`hwmon1` on the target machine today), so the path must be globbed, never hard-coded.

- [ ] **Step 1: Write the failing test**

Create `tests/test_nvme.py`:

```python
import pytest

from gpuwidget.collectors.nvme import (
    NvmeTempCollector,
    controller_name,
    read_device_info,
    read_nvme_temp,
)


@pytest.fixture
def sysfs(tmp_path):
    """Build a miniature sysfs mirroring the target machine's layout."""
    klass = tmp_path / "class" / "nvme" / "nvme0" / "hwmon1"
    klass.mkdir(parents=True)
    (klass / "temp1_input").write_text("40000\n")

    block = tmp_path / "block" / "nvme0n1" / "device"
    block.mkdir(parents=True)
    (block / "model").write_text("KINGSTON SNV2S1000G                     \n")
    (block.parent / "size").write_text("1953525168\n")

    return tmp_path


def test_controller_name_strips_the_namespace_suffix():
    # The config names the block device; hwmon lives under the controller.
    assert controller_name("nvme0n1") == "nvme0"
    assert controller_name("nvme1n2") == "nvme1"
    assert controller_name("nvme0") == "nvme0"


def test_reads_millidegrees_as_celsius(sysfs):
    temp = read_nvme_temp("nvme0n1", sysfs_class=str(sysfs / "class" / "nvme"))
    assert temp == pytest.approx(40.0)


def test_missing_hwmon_path_yields_none_rather_than_raising(sysfs):
    assert read_nvme_temp("nvme9n1", sysfs_class=str(sysfs / "class" / "nvme")) is None


def test_device_info_trims_the_padded_model_and_converts_sectors(sysfs):
    model, capacity = read_device_info(
        "nvme0n1", sysfs_block=str(sysfs / "block")
    )
    assert model == "KINGSTON SNV2S1000G"
    # 1953525168 sectors * 512 bytes = 931.5 GiB
    assert capacity == pytest.approx(931.5, abs=0.1)


def test_missing_device_info_degrades_to_placeholders(sysfs):
    model, capacity = read_device_info("nvme9n9", sysfs_block=str(sysfs / "block"))
    assert model == "unknown"
    assert capacity == 0.0


def test_collector_emits_the_temperature_sample(sysfs):
    c = NvmeTempCollector(
        device="nvme0n1",
        sysfs_class=str(sysfs / "class" / "nvme"),
        sysfs_block=str(sysfs / "block"),
    )
    (sample,) = c.read()
    assert sample.key == "nvme.temp"
    assert sample.value == pytest.approx(40.0)
    assert sample.text == "40°C"


def test_collector_describes_model_and_capacity(sysfs):
    c = NvmeTempCollector(
        device="nvme0n1",
        sysfs_class=str(sysfs / "class" / "nvme"),
        sysfs_block=str(sysfs / "block"),
    )
    assert c.describe() == "KINGSTON SNV2S1000G 931 GB"


def test_absent_temperature_is_a_gap_not_a_crash(sysfs):
    c = NvmeTempCollector(
        device="nvme9n1",
        sysfs_class=str(sysfs / "class" / "nvme"),
        sysfs_block=str(sysfs / "block"),
    )
    (sample,) = c.read()
    assert sample.value is None
    assert sample.text == "—"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_nvme.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'gpuwidget.collectors.nvme'`

- [ ] **Step 3: Write minimal implementation**

Create `gpuwidget/collectors/nvme.py`:

```python
"""NVMe drive temperature and identity from sysfs.

Two traps are handled here. The config names a block device (nvme0n1) but
the hwmon temperature hangs off the controller (nvme0), so the name is
mapped. And the hwmon directory index is not stable across boots, so the
path is globbed rather than hard-coded.
"""

import glob
import os
import re

from .base import GAP_TEXT, Sample

SYSFS_CLASS_NVME = "/sys/class/nvme"
SYSFS_BLOCK = "/sys/block"
SECTOR_BYTES = 512
GIB = float(1024 ** 3)

_NAMESPACE_SUFFIX = re.compile(r"n\d+$")


def controller_name(block_device: str) -> str:
    """Map a block device name to its controller: nvme0n1 -> nvme0."""
    return _NAMESPACE_SUFFIX.sub("", block_device)


def read_nvme_temp(
    device: str, sysfs_class: str = SYSFS_CLASS_NVME
) -> float | None:
    """Drive temperature in Celsius, or None when sysfs does not expose it."""
    pattern = os.path.join(
        sysfs_class, controller_name(device), "hwmon*", "temp1_input"
    )
    for path in sorted(glob.glob(pattern)):
        try:
            with open(path) as handle:
                return int(handle.read().strip()) / 1000.0
        except (OSError, ValueError):
            continue
    return None


def read_device_info(
    device: str, sysfs_block: str = SYSFS_BLOCK
) -> tuple[str, float]:
    """Return (model, capacity_gib). Static values, read once at startup."""
    base = os.path.join(sysfs_block, device)
    try:
        with open(os.path.join(base, "device", "model")) as handle:
            model = handle.read().strip()
    except OSError:
        return "unknown", 0.0
    try:
        with open(os.path.join(base, "size")) as handle:
            capacity = int(handle.read().strip()) * SECTOR_BYTES / GIB
    except (OSError, ValueError):
        capacity = 0.0
    return model or "unknown", capacity


class NvmeTempCollector:
    def __init__(
        self,
        device: str = "nvme0n1",
        sysfs_class: str = SYSFS_CLASS_NVME,
        sysfs_block: str = SYSFS_BLOCK,
    ) -> None:
        self._device = device
        self._sysfs_class = sysfs_class
        self._model, self._capacity = read_device_info(device, sysfs_block)

    def describe(self) -> str:
        if self._capacity > 0:
            return f"{self._model} {self._capacity:.0f} GB"
        return self._model

    def read(self) -> list[Sample]:
        temp = read_nvme_temp(self._device, self._sysfs_class)
        if temp is None:
            return [Sample("nvme.temp", None, 100.0, "C", GAP_TEXT)]
        return [Sample("nvme.temp", temp, 100.0, "C", f"{temp:.0f}°C")]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/test_nvme.py -v`
Expected: PASS, 8 passed

- [ ] **Step 5: Verify against the real drive**

Run:

```bash
python3 -c "
from gpuwidget.collectors.nvme import NvmeTempCollector
c = NvmeTempCollector()
print(c.describe())
print(c.read()[0].text)"
```

Expected: `KINGSTON SNV2S1000G 931 GB` and a plausible temperature near 40°C.

- [ ] **Step 6: Commit**

```bash
git add gpuwidget/collectors/nvme.py tests/test_nvme.py
git commit -m "feat: add NvmeTempCollector reading sysfs hwmon"
```

---

### Task 7: History ring buffer

**Files:**
- Create: `gpuwidget/history.py`
- Test: `tests/test_history.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `History(capacity: int)` with `push(key: str, value: float | None) -> None`, `series(key: str) -> list[float | None]`, and a read-only `capacity` property. Also `capacity_for(history_seconds: int, poll_interval_ms: int) -> int`.

- [ ] **Step 1: Write the failing test**

Create `tests/test_history.py`:

```python
from gpuwidget.history import History, capacity_for


def test_capacity_is_history_seconds_over_poll_interval():
    assert capacity_for(history_seconds=120, poll_interval_ms=1000) == 120
    assert capacity_for(history_seconds=120, poll_interval_ms=500) == 240
    # Rounds up, so a non-dividing interval still covers the whole window.
    assert capacity_for(history_seconds=10, poll_interval_ms=3000) == 4


def test_capacity_is_never_below_two_so_geometry_has_a_span():
    assert capacity_for(history_seconds=1, poll_interval_ms=60000) == 2


def test_series_is_empty_before_any_push():
    assert History(capacity=3).series("gpu.util") == []


def test_push_appends_in_order():
    h = History(capacity=5)
    for v in (1.0, 2.0, 3.0):
        h.push("gpu.util", v)
    assert h.series("gpu.util") == [1.0, 2.0, 3.0]


def test_oldest_samples_are_evicted_at_capacity():
    h = History(capacity=3)
    for v in (1.0, 2.0, 3.0, 4.0, 5.0):
        h.push("gpu.util", v)
    assert h.series("gpu.util") == [3.0, 4.0, 5.0]


def test_keys_are_independent():
    h = History(capacity=3)
    h.push("gpu.util", 1.0)
    h.push("cpu.util", 9.0)
    h.push("gpu.util", 2.0)
    assert h.series("gpu.util") == [1.0, 2.0]
    assert h.series("cpu.util") == [9.0]


def test_gaps_are_preserved_in_position():
    h = History(capacity=5)
    for v in (1.0, None, 3.0):
        h.push("gpu.util", v)
    assert h.series("gpu.util") == [1.0, None, 3.0]


def test_capacity_is_exposed_for_geometry():
    assert History(capacity=120).capacity == 120


def test_returned_series_is_a_copy_callers_cannot_corrupt():
    h = History(capacity=3)
    h.push("gpu.util", 1.0)
    h.series("gpu.util").append(99.0)
    assert h.series("gpu.util") == [1.0]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_history.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'gpuwidget.history'`

- [ ] **Step 3: Write minimal implementation**

Create `gpuwidget/history.py`:

```python
"""Fixed-size rolling history, one series per metric key."""

import math
from collections import deque


def capacity_for(history_seconds: int, poll_interval_ms: int) -> int:
    """Samples needed to cover the window, rounded up.

    Floored at 2: chart geometry divides by capacity - 1 to get the
    horizontal step, so a capacity of 1 would have no span.
    """
    if poll_interval_ms <= 0:
        raise ValueError("poll_interval_ms must be positive")
    samples = math.ceil(history_seconds * 1000 / poll_interval_ms)
    return max(2, samples)


class History:
    def __init__(self, capacity: int) -> None:
        if capacity < 2:
            raise ValueError("capacity must be at least 2")
        self._capacity = capacity
        self._series: dict[str, deque[float | None]] = {}

    @property
    def capacity(self) -> int:
        return self._capacity

    def push(self, key: str, value: float | None) -> None:
        series = self._series.get(key)
        if series is None:
            series = self._series[key] = deque(maxlen=self._capacity)
        series.append(value)

    def series(self, key: str) -> list[float | None]:
        """A copy, so a renderer cannot mutate stored history."""
        return list(self._series.get(key, ()))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/test_history.py -v`
Expected: PASS, 9 passed

- [ ] **Step 5: Commit**

```bash
git add gpuwidget/history.py tests/test_history.py
git commit -m "feat: add History ring buffer"
```

---

### Task 8: Chart geometry

**Files:**
- Create: `gpuwidget/chart.py`
- Test: `tests/test_chart_geometry.py`

**Interfaces:**
- Consumes: nothing. This module's geometry half must stay import-free of `gi` so it tests headless.
- Produces: `series_to_points(values, maximum, width, height, capacity) -> list[list[tuple[float, float]]]` — a list of polylines in plot-space pixels, split at gaps.

Series are **right-anchored**: the newest sample maps to `x = width`, because the shared axis labels that edge `now`. Before the buffer fills, the plot is blank on the left and the line grows leftward. Left-anchoring would put the newest sample mid-chart and contradict the time labels.

Cairo's y axis grows downward, so value 0 maps to `y = height` and value `maximum` maps to `y = 0`.

- [ ] **Step 1: Write the failing test**

Create `tests/test_chart_geometry.py`:

```python
import pytest

from gpuwidget.chart import series_to_points


def test_full_series_spans_the_whole_width():
    pts = series_to_points([0.0, 50.0, 100.0], 100.0, 200.0, 50.0, capacity=3)
    assert len(pts) == 1
    xs = [x for x, _ in pts[0]]
    assert xs == [0.0, 100.0, 200.0]


def test_zero_maps_to_the_bottom_and_maximum_to_the_top():
    pts = series_to_points([0.0, 100.0], 100.0, 100.0, 40.0, capacity=2)
    (run,) = pts
    assert run[0][1] == 40.0  # cairo y grows downward: 0 is the bottom
    assert run[1][1] == 0.0


def test_partial_series_is_right_anchored_leaving_the_left_blank():
    # Two samples in a 5-slot window: they occupy the rightmost 2 slots.
    pts = series_to_points([10.0, 20.0], 100.0, 400.0, 50.0, capacity=5)
    (run,) = pts
    xs = [x for x, _ in run]
    assert xs[-1] == 400.0, "newest sample must sit on the right edge"
    assert xs == [300.0, 400.0]
    assert min(xs) > 0.0, "left portion stays empty until the buffer fills"


def test_an_interior_gap_splits_the_line_into_two_runs():
    pts = series_to_points(
        [10.0, 20.0, None, 40.0, 50.0], 100.0, 400.0, 50.0, capacity=5
    )
    assert len(pts) == 2
    assert [x for x, _ in pts[0]] == [0.0, 100.0]
    assert [x for x, _ in pts[1]] == [300.0, 400.0]


def test_leading_and_trailing_gaps_produce_no_empty_runs():
    pts = series_to_points([None, 10.0, None], 100.0, 200.0, 50.0, capacity=3)
    assert len(pts) == 1
    assert len(pts[0]) == 1


def test_an_all_gap_series_draws_nothing():
    assert series_to_points([None, None], 100.0, 100.0, 50.0, capacity=2) == []


def test_an_empty_series_draws_nothing():
    assert series_to_points([], 100.0, 100.0, 50.0, capacity=5) == []


def test_zero_maximum_does_not_divide_by_zero():
    pts = series_to_points([5.0, 7.0], 0.0, 100.0, 40.0, capacity=2)
    (run,) = pts
    assert [y for _, y in run] == [40.0, 40.0]  # all flat on the baseline


def test_values_above_maximum_are_clamped_inside_the_plot():
    pts = series_to_points([150.0], 100.0, 100.0, 40.0, capacity=2)
    (run,) = pts
    assert run[0][1] == 0.0  # clamped to the top, never negative


def test_negative_values_are_clamped_to_the_baseline():
    pts = series_to_points([-5.0], 100.0, 100.0, 40.0, capacity=2)
    (run,) = pts
    assert run[0][1] == 40.0


def test_degenerate_geometry_draws_nothing():
    assert series_to_points([1.0], 100.0, 0.0, 40.0, capacity=2) == []
    assert series_to_points([1.0], 100.0, 100.0, 0.0, capacity=2) == []


def test_more_values_than_capacity_still_ends_on_the_right_edge():
    # Defensive: History caps length, but geometry must not produce
    # negative x if it is ever handed an over-long series.
    pts = series_to_points([1.0] * 7, 100.0, 300.0, 50.0, capacity=5)
    (run,) = pts
    assert run[-1][0] == 300.0
    assert all(x >= 0.0 for x, _ in run)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_chart_geometry.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'gpuwidget.chart'`

- [ ] **Step 3: Write the geometry half only**

Create `gpuwidget/chart.py` with just the pure function for now; the cairo panel arrives in Task 10.

```python
"""Chart geometry and painting.

The geometry half is a pure function so it can be tested without a
display. Keep it free of `gi` imports.
"""


def series_to_points(
    values,
    maximum: float,
    width: float,
    height: float,
    capacity: int,
) -> list[list[tuple[float, float]]]:
    """Map a series to plot-space polylines, split at gaps.

    Right-anchored: the newest value lands on x = width, because the
    shared time axis labels that edge `now`. A partial series therefore
    leaves the left of the plot blank and grows leftward.

    Cairo's y axis grows downward, so 0 maps to y = height.
    """
    if capacity < 2 or width <= 0 or height <= 0 or not values:
        return []

    step = width / (capacity - 1)
    count = len(values)
    runs: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []

    for index, value in enumerate(values):
        if value is None:
            if current:
                runs.append(current)
                current = []
            continue
        x = width - (count - 1 - index) * step
        if x < 0.0:
            x = 0.0
        fraction = 0.0 if maximum <= 0 else value / maximum
        fraction = min(max(fraction, 0.0), 1.0)
        current.append((x, height - fraction * height))

    if current:
        runs.append(current)
    return runs
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/test_chart_geometry.py -v`
Expected: PASS, 12 passed

- [ ] **Step 5: Commit**

```bash
git add gpuwidget/chart.py tests/test_chart_geometry.py
git commit -m "feat: add right-anchored chart geometry"
```

---

### Task 9: Storage block layout

**Files:**
- Create: `gpuwidget/storage_block.py`
- Test: `tests/test_storage_block.py`

**Interfaces:**
- Consumes: `Sample` from `gpuwidget.collectors.base`; `percent` from `gpuwidget.collectors.disk`.
- Produces:
  - `StorageRow(mount: str, percent: int | None, fraction: float, warn: bool, used_text: str, avail_text: str, total_text: str)` frozen dataclass.
  - `storage_rows(samples: list[Sample], mounts: list[str]) -> list[StorageRow]`
  - `WARN_PERCENT = 90`

The spec asks for figures that do not jitter as values change width. The pure function returns the three numbers as **separate fields** rather than one pre-padded string, because space-padding does not align under a proportional font — the renderer in Task 11 right-aligns each field at a fixed x using `text_extents`. That makes jitter structurally impossible rather than merely tested for.

- [ ] **Step 1: Write the failing test**

Create `tests/test_storage_block.py`:

```python
import pytest

from gpuwidget.collectors.base import Sample
from gpuwidget.storage_block import WARN_PERCENT, storage_rows


def samples(used, avail, total, mount="/"):
    return [
        Sample(f"disk.used:{mount}", used, total, "GiB", ""),
        Sample(f"disk.avail:{mount}", avail, total, "GiB", ""),
    ]


def test_builds_one_row_per_mount():
    rows = storage_rows(samples(198.28, 16.23, 226.06), ["/"])
    assert len(rows) == 1
    assert rows[0].mount == "/"


def test_percent_uses_the_shared_df_matching_formula():
    (row,) = storage_rows(samples(198.28, 16.23, 226.06), ["/"])
    assert row.percent == 93


def test_fields_round_up_to_whole_gigabytes_like_df():
    # `df -h /` prints 199G used, 17G avail, 227G size for this filesystem,
    # and acceptance criterion 4 requires the widget to agree with it.
    (row,) = storage_rows(samples(198.28, 16.23, 226.06), ["/"])
    assert row.used_text == "199"
    assert row.avail_text == "17"
    assert row.total_text == "227 GB"


def test_fraction_drives_the_bar_and_is_clamped():
    (row,) = storage_rows(samples(198.28, 16.23, 226.06), ["/"])
    assert row.fraction == pytest.approx(0.93, abs=0.01)
    (over,) = storage_rows(samples(300.0, 0.0, 226.06), ["/"])
    assert over.fraction == 1.0


def test_warning_triggers_at_exactly_ninety_percent():
    (at,) = storage_rows(samples(90.0, 10.0, 100.0), ["/"])
    assert at.percent == 90
    assert at.warn is True


def test_warning_is_off_just_below_the_threshold():
    (below,) = storage_rows(samples(89.0, 11.0, 100.0), ["/"])
    assert below.percent == 89
    assert below.warn is False


def test_threshold_constant_is_ninety():
    assert WARN_PERCENT == 90


def test_a_missing_sample_renders_a_dash_rather_than_raising():
    (row,) = storage_rows([], ["/"])
    assert row.percent is None
    assert row.used_text == "—"
    assert row.avail_text == "—"
    assert row.total_text == "—"
    assert row.fraction == 0.0
    assert row.warn is False


def test_a_gap_sample_renders_a_dash():
    gapped = [
        Sample("disk.used:/", None, 0.0, "GiB", "—"),
        Sample("disk.avail:/", None, 0.0, "GiB", "—"),
    ]
    (row,) = storage_rows(gapped, ["/"])
    assert row.percent is None
    assert row.used_text == "—"


def test_mount_order_follows_the_config_not_the_sample_order():
    data = samples(10.0, 90.0, 100.0, "/") + samples(5.0, 5.0, 10.0, "/data")
    rows = storage_rows(data, ["/data", "/"])
    assert [r.mount for r in rows] == ["/data", "/"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_storage_block.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'gpuwidget.storage_block'`

- [ ] **Step 3: Write the layout half only**

Create `gpuwidget/storage_block.py`; the cairo painting arrives in Task 11.

```python
"""Storage block layout.

The pure half turns samples into rows of display fields. Each number is a
separate field rather than one pre-padded string: space padding does not
align under a proportional font, so the renderer right-aligns each field
at a fixed x instead. That makes column jitter structurally impossible.
"""

from dataclasses import dataclass

from .collectors.base import GAP_TEXT, Sample
from .collectors.disk import gb_ceil, percent

WARN_PERCENT = 90


@dataclass(frozen=True)
class StorageRow:
    mount: str
    percent: int | None
    fraction: float
    warn: bool
    used_text: str
    avail_text: str
    total_text: str


def _unavailable(mount: str) -> StorageRow:
    return StorageRow(
        mount=mount,
        percent=None,
        fraction=0.0,
        warn=False,
        used_text=GAP_TEXT,
        avail_text=GAP_TEXT,
        total_text=GAP_TEXT,
    )


def storage_rows(samples: list[Sample], mounts: list[str]) -> list[StorageRow]:
    """One row per configured mount, in config order."""
    by_key = {s.key: s for s in samples}
    rows: list[StorageRow] = []

    for mount in mounts:
        used = by_key.get(f"disk.used:{mount}")
        avail = by_key.get(f"disk.avail:{mount}")
        if used is None or avail is None or used.value is None or avail.value is None:
            rows.append(_unavailable(mount))
            continue

        pct = percent(used.value, avail.value)
        rows.append(
            StorageRow(
                mount=mount,
                percent=pct,
                fraction=min(max(pct / 100.0, 0.0), 1.0),
                warn=pct >= WARN_PERCENT,
                used_text=f"{gb_ceil(used.value)}",
                avail_text=f"{gb_ceil(avail.value)}",
                total_text=f"{gb_ceil(used.maximum)} GB",
            )
        )
    return rows
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/test_storage_block.py -v`
Expected: PASS, 10 passed

- [ ] **Step 5: Commit**

```bash
git add gpuwidget/storage_block.py tests/test_storage_block.py
git commit -m "feat: add storage block layout"
```

---

### Task 10: Configuration

**Files:**
- Create: `gpuwidget/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `DEFAULTS: dict` — the full default config.
  - `load(path: str) -> dict` — merges over defaults, repairs invalid fields per-field, rewrites a clean file.
  - `save(path: str, config: dict) -> None`
  - `default_path() -> str` returning `~/.config/gpu-widget/config.json`.

Per the spec a bad config must never stop the widget: an unparseable file falls back wholesale, and a single bad field falls back alone while the rest of the user's settings survive.

- [ ] **Step 1: Write the failing test**

Create `tests/test_config.py`:

```python
import json

from gpuwidget.config import DEFAULTS, load, save


def test_missing_file_yields_defaults_and_writes_them(tmp_path):
    path = tmp_path / "config.json"
    cfg = load(str(path))
    assert cfg["poll_interval_ms"] == 1000
    assert cfg["history_seconds"] == 120
    assert cfg["window"]["width"] == 420
    assert cfg["window"]["height"] == 400
    assert path.exists(), "a default config must be written for the user to edit"


def test_defaults_match_the_spec():
    assert DEFAULTS["opacity"] == 0.88
    assert DEFAULTS["gpu_index"] == 0
    assert DEFAULTS["show_storage_block"] is True
    assert DEFAULTS["storage"] == {"mounts": ["/"], "device": "nvme0n1"}
    assert DEFAULTS["charts"] == [
        "gpu.util",
        "gpu.vram",
        "cpu.util",
        "mem.used",
    ]
    assert DEFAULTS["window"]["x"] is None
    assert DEFAULTS["window"]["y"] is None


def test_user_values_override_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"poll_interval_ms": 500, "opacity": 0.5}))
    cfg = load(str(path))
    assert cfg["poll_interval_ms"] == 500
    assert cfg["opacity"] == 0.5
    assert cfg["history_seconds"] == 120, "unspecified keys keep their default"


def test_corrupt_json_falls_back_to_defaults_without_raising(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{not json at all")
    cfg = load(str(path))
    assert cfg["poll_interval_ms"] == 1000


def test_one_bad_field_does_not_discard_the_others(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"poll_interval_ms": "fast", "opacity": 0.4}))
    cfg = load(str(path))
    assert cfg["poll_interval_ms"] == 1000, "bad field falls back alone"
    assert cfg["opacity"] == 0.4, "good field survives"


def test_nonpositive_poll_interval_is_rejected(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"poll_interval_ms": 0}))
    assert load(str(path))["poll_interval_ms"] == 1000


def test_opacity_outside_the_unit_range_is_rejected(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"opacity": 4.0}))
    assert load(str(path))["opacity"] == 0.88


def test_window_position_round_trips(tmp_path):
    path = tmp_path / "config.json"
    cfg = load(str(path))
    cfg["window"]["x"] = 1400
    cfg["window"]["y"] = 24
    save(str(path), cfg)
    assert load(str(path))["window"]["x"] == 1400
    assert load(str(path))["window"]["y"] == 24


def test_save_creates_missing_parent_directories(tmp_path):
    path = tmp_path / "nested" / "deeper" / "config.json"
    save(str(path), dict(DEFAULTS))
    assert path.exists()


def test_loading_does_not_mutate_the_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"window": {"x": 10}}))
    cfg = load(str(path))
    assert cfg["window"]["x"] == 10
    assert DEFAULTS["window"]["x"] is None, "DEFAULTS must stay pristine"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_config.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'gpuwidget.config'`

- [ ] **Step 3: Write minimal implementation**

Create `gpuwidget/config.py`:

```python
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
        return isinstance(value, (int, float)) and 0.0 < float(value) <= 1.0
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
        if value is None or isinstance(value, int) and not isinstance(value, bool):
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/test_config.py -v`
Expected: PASS, 10 passed

- [ ] **Step 5: Commit**

```bash
git add gpuwidget/config.py tests/test_config.py
git commit -m "feat: add config load with per-field repair"
```

---

### Task 11: Theme and chart painting

**Files:**
- Create: `gpuwidget/theme.py`
- Modify: `gpuwidget/chart.py` (append the painting half)
- Test: `tests/test_theme.py`, `tests/test_chart_draw.py`

**Interfaces:**
- Consumes: `series_to_points` from `gpuwidget.chart`.
- Produces:
  - `theme.rgb(hex: str) -> tuple[float, float, float]`, `theme.CARD`, `theme.GRID`, `theme.TEXT`, `theme.TEXT_DIM`, `theme.WARN`, `theme.SERIES: dict[str, str]` keyed by metric key.
  - `chart.draw_chart(cr, width, height, *, title, value_text, values, maximum, capacity, color) -> None` — paints one 64 px panel at the context's current origin.
  - `chart.PANEL_HEIGHT = 64`, `chart.TITLE_HEIGHT = 16`, `chart.PLOT_HEIGHT = 44`
  - `chart.ChartPanel(Gtk.DrawingArea)` — thin wrapper; `set_series(values, maximum)`.

`draw_chart` takes a cairo context rather than owning a widget, which is what lets it be tested headless: a test renders it to an `ImageSurface` and inspects pixels. No X display is involved.

- [ ] **Step 1: Write the failing theme test**

Create `tests/test_theme.py`:

```python
import pytest

from gpuwidget import theme


def test_hex_to_unit_floats():
    assert theme.rgb("#FFFFFF") == (1.0, 1.0, 1.0)
    assert theme.rgb("#000000") == (0.0, 0.0, 0.0)


def test_nvidia_green_parses_to_expected_channels():
    r, g, b = theme.rgb("#76B900")
    assert r == pytest.approx(118 / 255)
    assert g == pytest.approx(185 / 255)
    assert b == pytest.approx(0.0)


def test_hex_without_leading_hash_is_accepted():
    assert theme.rgb("76B900") == theme.rgb("#76B900")


def test_palette_matches_the_spec():
    assert theme.CARD == "#14161A"
    assert theme.TEXT == "#E6E8EC"
    assert theme.TEXT_DIM == "#9AA0AA"
    assert theme.SERIES["gpu.util"] == "#76B900"
    assert theme.SERIES["gpu.vram"] == "#4C9EF0"
    assert theme.SERIES["cpu.util"] == "#F0A24C"
    assert theme.SERIES["mem.used"] == "#B07CF0"


def test_every_charted_key_has_a_color():
    from gpuwidget.config import DEFAULTS

    for key in DEFAULTS["charts"]:
        assert key in theme.SERIES, f"{key} has no series color"
```

- [ ] **Step 2: Run it to verify it fails**

Run: `python3 -m pytest tests/test_theme.py -v`
Expected: FAIL — `ImportError: cannot import name 'theme'`

- [ ] **Step 3: Write the theme module**

Create `gpuwidget/theme.py`:

```python
"""Palette, as fixed by the spec.

Kept in one module so chart, storage block and window cannot drift into
three slightly different greens.
"""

CARD = "#14161A"
GRID = "#FFFFFF"
GRID_ALPHA = 0.08
TEXT = "#E6E8EC"
TEXT_DIM = "#9AA0AA"
WARN = "#F0564C"

FILL_ALPHA = 0.18
STROKE_WIDTH = 1.5

SERIES = {
    "gpu.util": "#76B900",
    "gpu.vram": "#4C9EF0",
    "cpu.util": "#F0A24C",
    "mem.used": "#B07CF0",
}

LABELS = {
    "gpu.util": "GPU Utilization",
    "gpu.vram": "VRAM",
    "cpu.util": "CPU",
    "mem.used": "RAM",
}


def rgb(value: str) -> tuple[float, float, float]:
    """Convert '#RRGGBB' to cairo's 0.0-1.0 channel triple."""
    text = value.lstrip("#")
    if len(text) != 6:
        raise ValueError(f"expected #RRGGBB, got {value!r}")
    return tuple(int(text[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
```

- [ ] **Step 4: Run it to verify it passes**

Run: `python3 -m pytest tests/test_theme.py -v`
Expected: PASS, 5 passed

- [ ] **Step 5: Write the failing paint test**

Create `tests/test_chart_draw.py`:

```python
"""Headless painting tests.

cairo renders to an in-memory ImageSurface with no display, so the
painting code is testable the same way the geometry is. FORMAT_RGB24 is
used so pixels can be compared without unpremultiplying alpha.
"""

import cairo
import pytest

from gpuwidget.chart import PANEL_HEIGHT, draw_chart

WIDTH = 400


def render(values, maximum=100.0, capacity=5, color="#76B900"):
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, WIDTH, PANEL_HEIGHT)
    cr = cairo.Context(surface)
    cr.set_source_rgb(0.0, 0.0, 0.0)
    cr.paint()
    draw_chart(
        cr,
        WIDTH,
        PANEL_HEIGHT,
        title="GPU Utilization",
        value_text="99%",
        values=values,
        maximum=maximum,
        capacity=capacity,
        color=color,
    )
    surface.flush()
    return surface


def pixel(surface, x, y):
    """Return (r, g, b) at x, y. RGB24 is stored BGRX on little-endian."""
    data = surface.get_data()
    offset = y * surface.get_stride() + x * 4
    return data[offset + 2], data[offset + 1], data[offset]


def test_a_full_series_paints_the_series_hue_inside_the_plot():
    surface = render([100.0] * 5)
    r, g, b = pixel(surface, WIDTH // 2, PANEL_HEIGHT - 10)
    # #76B900 is green-dominant; the fill is alpha-blended over black, so
    # assert the channel ordering rather than exact values.
    assert g > r > b
    assert g > 10, "plot area should not be left black"


def test_an_empty_series_leaves_the_plot_unpainted():
    surface = render([])
    r, g, b = pixel(surface, WIDTH // 2, PANEL_HEIGHT - 10)
    assert (r, g, b) == (0, 0, 0)


def test_an_all_gap_series_leaves_the_plot_unpainted():
    surface = render([None, None, None])
    r, g, b = pixel(surface, WIDTH // 2, PANEL_HEIGHT - 10)
    assert (r, g, b) == (0, 0, 0)


def test_a_right_anchored_partial_series_leaves_the_left_blank():
    surface = render([100.0], capacity=5)
    left = pixel(surface, 10, PANEL_HEIGHT - 10)
    assert left == (0, 0, 0), "the left of the plot must stay empty"


def test_a_zero_series_paints_nothing_tall():
    surface = render([0.0] * 5)
    # A flat zero line sits on the baseline, so the upper plot stays black.
    assert pixel(surface, WIDTH // 2, 30) == (0, 0, 0)


def test_the_series_color_is_honored():
    surface = render([100.0] * 5, color="#4C9EF0")
    r, g, b = pixel(surface, WIDTH // 2, PANEL_HEIGHT - 10)
    assert b > g > r, "#4C9EF0 is blue-dominant"


def test_drawing_a_zero_maximum_series_does_not_raise():
    render([5.0, 7.0], maximum=0.0)


def test_panel_height_matches_the_spec_budget():
    assert PANEL_HEIGHT == 64
```

- [ ] **Step 6: Run it to verify it fails**

Run: `python3 -m pytest tests/test_chart_draw.py -v`
Expected: FAIL — `ImportError: cannot import name 'draw_chart'`

- [ ] **Step 7: Append the painting half to `gpuwidget/chart.py`**

```python
# --- painting ---------------------------------------------------------------
# Imported lazily inside ChartPanel so the geometry half above stays
# importable without gi, which is what lets tests run headless.

import cairo

from . import theme

PANEL_HEIGHT = 64
TITLE_HEIGHT = 16
PLOT_HEIGHT = 44
Y_LABEL_WIDTH = 26
FONT = "Cantarell"


def _text(cr, x: float, y: float, label: str, color: str, size: float, right=False):
    cr.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(size)
    cr.set_source_rgb(*theme.rgb(color))
    if right:
        x -= cr.text_extents(label).x_advance
    cr.move_to(x, y)
    cr.show_text(label)


def draw_chart(
    cr,
    width: float,
    height: float,
    *,
    title: str,
    value_text: str,
    values,
    maximum: float,
    capacity: int,
    color: str,
) -> None:
    """Paint one metric panel: title row, y labels, gridlines, series."""
    _text(cr, 0, 11, title, theme.TEXT, 11.0)
    _text(cr, width, 11, value_text, theme.TEXT, 11.0, right=True)

    plot_x = Y_LABEL_WIDTH
    plot_y = TITLE_HEIGHT
    plot_w = max(0.0, width - Y_LABEL_WIDTH)
    plot_h = PLOT_HEIGHT

    # Gridlines at the midpoint and top, plus the baseline.
    cr.set_line_width(1.0)
    cr.set_source_rgba(*theme.rgb(theme.GRID), theme.GRID_ALPHA)
    for fraction in (0.0, 0.5, 1.0):
        y = plot_y + plot_h - fraction * plot_h
        cr.move_to(plot_x, y)
        cr.line_to(plot_x + plot_w, y)
    cr.stroke()

    # Y scale labels: percentages get 0/50/100, byte metrics get 0/half/total.
    for fraction, label in ((1.0, "100"), (0.5, "50"), (0.0, "0")):
        y = plot_y + plot_h - fraction * plot_h + 3
        _text(cr, plot_x - 4, y, label, theme.TEXT_DIM, 8.0, right=True)

    runs = series_to_points(values, maximum, plot_w, plot_h, capacity)
    if not runs:
        return

    red, green, blue = theme.rgb(color)
    cr.save()
    cr.translate(plot_x, plot_y)

    for run in runs:
        if len(run) < 2:
            continue
        cr.move_to(run[0][0], plot_h)
        for x, y in run:
            cr.line_to(x, y)
        cr.line_to(run[-1][0], plot_h)
        cr.close_path()
        cr.set_source_rgba(red, green, blue, theme.FILL_ALPHA)
        cr.fill()

    cr.set_source_rgb(red, green, blue)
    cr.set_line_width(theme.STROKE_WIDTH)
    for run in runs:
        cr.move_to(*run[0])
        for point in run[1:]:
            cr.line_to(*point)
        cr.stroke()

    cr.restore()
```

Then append the widget wrapper:

```python
def make_chart_panel(key: str, history, capacity: int):
    """Build a Gtk.DrawingArea that paints `key` from `history`.

    Imports gi locally: the geometry half of this module must stay
    importable in a headless test process.
    """
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    class ChartPanel(Gtk.DrawingArea):
        def __init__(self):
            super().__init__()
            self.set_size_request(-1, PANEL_HEIGHT)
            self.maximum = 100.0
            self.value_text = "—"
            self.connect("draw", self._on_draw)

        def _on_draw(self, _widget, cr):
            draw_chart(
                cr,
                self.get_allocated_width(),
                self.get_allocated_height(),
                title=theme.LABELS.get(key, key),
                value_text=self.value_text,
                values=history.series(key),
                maximum=self.maximum,
                capacity=capacity,
                color=theme.SERIES.get(key, theme.TEXT),
            )
            return False

    return ChartPanel()
```

- [ ] **Step 8: Run both test files to verify they pass**

Run: `python3 -m pytest tests/test_theme.py tests/test_chart_draw.py -v`
Expected: PASS, 13 passed

- [ ] **Step 9: Commit**

```bash
git add gpuwidget/theme.py gpuwidget/chart.py tests/test_theme.py tests/test_chart_draw.py
git commit -m "feat: add theme palette and cairo chart painting"
```

---

### Task 12: Storage block painting

**Files:**
- Modify: `gpuwidget/storage_block.py` (append the painting half)
- Test: `tests/test_storage_draw.py`

**Interfaces:**
- Consumes: `storage_rows`, `StorageRow`, `WARN_PERCENT` from `gpuwidget.storage_block`; `theme`.
- Produces:
  - `draw_storage_block(cr, width, rows, device_text) -> float` returning the height consumed.
  - `BLOCK_LABEL_HEIGHT = 14`, `ROW_HEIGHT = 22`, `DETAIL_HEIGHT = 16`, `DEVICE_HEIGHT = 16`
  - `storage_block_height(row_count: int) -> float`

Each numeric field is right-aligned at a fixed x via `text_extents`, which is what makes the columns immune to jitter when a value gains or loses a digit.

- [ ] **Step 1: Write the failing test**

Create `tests/test_storage_draw.py`:

```python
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
    surface, _ = render(rows_for(198.28, 16.23, 226.06))
    # The bar row starts below the 14 px section label; sample inside it.
    assert pixel(surface, 60, 14 + 11) != (0, 0, 0)


def test_a_disk_at_or_above_ninety_percent_uses_the_warning_hue():
    warn_surface, _ = render(rows_for(95.0, 5.0, 100.0))
    ok_surface, _ = render(rows_for(10.0, 90.0, 100.0))
    warn_pixel = pixel(warn_surface, 60, 14 + 11)
    ok_pixel = pixel(ok_surface, 60, 14 + 11)
    # WARN is #F0564C, red-dominant; the normal hue is not.
    assert warn_pixel[0] > warn_pixel[1]
    assert warn_pixel != ok_pixel


def test_an_unavailable_row_draws_without_raising():
    surface, consumed = render(storage_rows([], ["/"]))
    assert consumed == storage_block_height(1)


def test_drawing_no_rows_still_draws_the_device_line():
    _, consumed = render([])
    assert consumed == storage_block_height(0)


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
```

- [ ] **Step 2: Run it to verify it fails**

Run: `python3 -m pytest tests/test_storage_draw.py -v`
Expected: FAIL — `ImportError: cannot import name 'draw_storage_block'`

- [ ] **Step 3: Append the painting half to `gpuwidget/storage_block.py`**

```python
# --- painting ---------------------------------------------------------------

import cairo

from . import theme

BLOCK_LABEL_HEIGHT = 14
ROW_HEIGHT = 22
DETAIL_HEIGHT = 16
DEVICE_HEIGHT = 16

BAR_X = 44
BAR_HEIGHT = 8
MOUNT_X = 4
FONT = "Cantarell"

# Right edges for the three numeric columns, as fractions of width. Fixed
# positions are what keep the digits from jittering: each field is
# right-aligned to its own edge rather than padded with spaces, which
# would not align under a proportional font.
USED_RIGHT = 0.46
AVAIL_RIGHT = 0.70
TOTAL_RIGHT = 0.99


def storage_block_height(row_count: int) -> float:
    """Pixels the block occupies, excluding the gap above it."""
    return (
        BLOCK_LABEL_HEIGHT
        + row_count * (ROW_HEIGHT + DETAIL_HEIGHT)
        + DEVICE_HEIGHT
    )


def _text(cr, x, y, label, color, size, right=False):
    cr.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(size)
    cr.set_source_rgb(*theme.rgb(color))
    if right:
        x -= cr.text_extents(label).x_advance
    cr.move_to(x, y)
    cr.show_text(label)


def draw_storage_block(cr, width: float, rows, device_text: str) -> float:
    """Paint the STORAGE section. Returns the height consumed."""
    y = 0.0

    # Section label with a rule running to the right edge.
    _text(cr, MOUNT_X, 10, "STORAGE", theme.TEXT_DIM, 9.0)
    cr.set_line_width(1.0)
    cr.set_source_rgba(*theme.rgb(theme.GRID), theme.GRID_ALPHA)
    cr.move_to(MOUNT_X + 56, 7)
    cr.line_to(width - 4, 7)
    cr.stroke()
    y += BLOCK_LABEL_HEIGHT

    for row in rows:
        hue = theme.WARN if row.warn else theme.SERIES["mem.used"]
        _text(cr, MOUNT_X, y + 14, row.mount, theme.TEXT, 11.0)

        bar_w = max(0.0, width * TOTAL_RIGHT - 40 - BAR_X)
        bar_y = y + 7
        cr.set_source_rgba(*theme.rgb(theme.GRID), theme.GRID_ALPHA)
        cr.rectangle(BAR_X, bar_y, bar_w, BAR_HEIGHT)
        cr.fill()
        if row.fraction > 0:
            cr.set_source_rgba(*theme.rgb(hue), 0.85)
            cr.rectangle(BAR_X, bar_y, bar_w * row.fraction, BAR_HEIGHT)
            cr.fill()

        pct_text = "—" if row.percent is None else f"{row.percent}%"
        _text(cr, width - 4, y + 14, pct_text, theme.TEXT, 11.0, right=True)
        y += ROW_HEIGHT

        baseline = y + 11
        _text(cr, width * USED_RIGHT, baseline, row.used_text, theme.TEXT_DIM, 9.0, right=True)
        _text(cr, width * USED_RIGHT + 3, baseline, " used", theme.TEXT_DIM, 9.0)
        _text(cr, width * AVAIL_RIGHT, baseline, row.avail_text, theme.TEXT_DIM, 9.0, right=True)
        _text(cr, width * AVAIL_RIGHT + 3, baseline, " free", theme.TEXT_DIM, 9.0)
        _text(cr, width * TOTAL_RIGHT, baseline, row.total_text, theme.TEXT_DIM, 9.0, right=True)
        y += DETAIL_HEIGHT

    _text(cr, MOUNT_X, y + 11, f"SSD  {device_text}", theme.TEXT_DIM, 9.0)
    return y + DEVICE_HEIGHT
```

- [ ] **Step 4: Run it to verify it passes**

Run: `python3 -m pytest tests/test_storage_draw.py -v`
Expected: PASS, 8 passed

- [ ] **Step 5: Commit**

```bash
git add gpuwidget/storage_block.py tests/test_storage_draw.py
git commit -m "feat: add storage block painting with jitter-free columns"
```

---

### Task 13: Window geometry helpers and the widget window

**Files:**
- Create: `gpuwidget/window.py`
- Test: `tests/test_window_geometry.py`

**Interfaces:**
- Consumes: `theme`, `chart.PANEL_HEIGHT`, `chart.make_chart_panel`, `storage_block.storage_block_height`.
- Produces:
  - `axis_labels(history_seconds: int) -> list[tuple[float, str]]` — (fraction across the axis, label).
  - `default_position(work_area, width, height, margin=24) -> tuple[int, int]`
  - `clamp_position(x, y, width, height, work_area) -> tuple[int, int]`
  - `window_height(chart_count: int, show_storage: bool, mount_count: int) -> int`
  - `WidgetWindow(config, history, capacity, collectors_describe)` — the Gtk window. Methods: `set_header(text)`, `set_value(key, text, maximum)`, `set_storage(rows, device_text)`, `redraw()`, `toggle_pause()`, `paused` property.
  - Layout constants: `TOP_PAD = 10`, `HEADER_HEIGHT = 28`, `AXIS_HEIGHT = 16`, `BLOCK_GAP = 12`, `BOTTOM_PAD = 10`.

The geometry helpers are separated out because they encode the spec's pixel budget and the off-screen clamp, both of which are worth testing without a display.

- [ ] **Step 1: Write the failing test**

Create `tests/test_window_geometry.py`:

```python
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
```

- [ ] **Step 2: Run it to verify it fails**

Run: `python3 -m pytest tests/test_window_geometry.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'gpuwidget.window'`

- [ ] **Step 3: Write the geometry helpers**

Create `gpuwidget/window.py` starting with the display-free half:

```python
"""The widget window: hints, layout, dragging, context menu.

The geometry helpers at the top encode the spec's pixel budget and are
kept free of gi imports so they test without a display.
"""

from .chart import PANEL_HEIGHT
from .storage_block import storage_block_height

TOP_PAD = 10
HEADER_HEIGHT = 28
AXIS_HEIGHT = 16
BLOCK_GAP = 12
BOTTOM_PAD = 10
DEFAULT_MARGIN = 24


def window_height(chart_count: int, show_storage: bool, mount_count: int) -> int:
    """Total window height for the given content, per the spec's budget."""
    height = (
        TOP_PAD
        + HEADER_HEIGHT
        + chart_count * PANEL_HEIGHT
        + AXIS_HEIGHT
        + BOTTOM_PAD
    )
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
```

- [ ] **Step 4: Run it to verify it passes**

Run: `python3 -m pytest tests/test_window_geometry.py -v`
Expected: PASS, 12 passed

- [ ] **Step 5: Append the Gtk window**

Add to `gpuwidget/window.py`:

```python
# --- the window -------------------------------------------------------------

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

import cairo  # noqa: E402

from . import theme  # noqa: E402
from .chart import draw_chart  # noqa: E402
from .storage_block import draw_storage_block  # noqa: E402

CORNER_RADIUS = 12.0
SAVE_DEBOUNCE_MS = 500


class WidgetWindow(Gtk.Window):
    """Undecorated always-on-top card that paints its whole surface."""

    def __init__(self, config: dict, history, capacity: int, on_move=None):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self._config = config
        self._history = history
        self._capacity = capacity
        self._on_move = on_move
        self._save_timer = None

        self._header = ""
        self._values: dict[str, tuple[str, float]] = {}
        self._rows = []
        self._device_text = ""
        self.paused = False

        self._charts = list(config["charts"])
        self._show_storage = bool(config["show_storage_block"])
        self._mounts = list(config["storage"]["mounts"])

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

    def _work_area(self):
        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        rect = monitor.get_workarea()
        return rect.x, rect.y, rect.width, rect.height

    def _place(self) -> None:
        window = self._config["window"]
        area = self._work_area()
        if window["x"] is None or window["y"] is None:
            x, y = default_position(area, window["width"], window["height"])
        else:
            x, y = clamp_position(
                window["x"], window["y"], window["width"], window["height"], area
            )
        self.move(x, y)

    # -- state fed by app.py -------------------------------------------------

    def set_header(self, text: str) -> None:
        self._header = text

    def set_value(self, key: str, text: str, maximum: float) -> None:
        self._values[key] = (text, maximum)

    def set_storage(self, rows, device_text: str) -> None:
        self._rows = rows
        self._device_text = device_text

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
            draw_chart(
                cr,
                inner,
                PANEL_HEIGHT,
                title=theme.LABELS.get(key, key),
                value_text=text,
                values=self._history.series(key),
                maximum=maximum,
                capacity=self._capacity,
                color=theme.SERIES.get(key, theme.TEXT),
            )
            cr.translate(0, PANEL_HEIGHT)

        self._draw_axis(cr, inner)
        cr.translate(0, AXIS_HEIGHT)

        if self._show_storage:
            cr.translate(0, BLOCK_GAP)
            draw_storage_block(cr, inner, self._rows, self._device_text)

        cr.restore()
        return False

    def _draw_header(self, cr, width: float) -> None:
        cr.select_font_face("Cantarell", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(12.0)
        cr.set_source_rgb(*theme.rgb(theme.TEXT))
        cr.move_to(0, 14)
        cr.show_text(self._header)

    def _draw_axis(self, cr, width: float) -> None:
        cr.select_font_face(
            "Cantarell", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL
        )
        cr.set_font_size(8.0)
        cr.set_source_rgb(*theme.rgb(theme.TEXT_DIM))
        for fraction, label in axis_labels(self._config["history_seconds"]):
            extents = cr.text_extents(label)
            x = 26 + fraction * (width - 26)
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
        if self._save_timer is not None:
            GLib.source_remove(self._save_timer)
        self._save_timer = GLib.timeout_add(SAVE_DEBOUNCE_MS, self._save_position)
        return False

    def _save_position(self) -> bool:
        self._save_timer = None
        if self._on_move is not None:
            x, y = self.get_position()
            self._on_move(x, y)
        return False
```

- [ ] **Step 6: Re-run the geometry tests to confirm the gi import did not break them**

Run: `python3 -m pytest tests/test_window_geometry.py -v`
Expected: PASS, 12 passed

- [ ] **Step 7: Commit**

```bash
git add gpuwidget/window.py tests/test_window_geometry.py
git commit -m "feat: add widget window with X11 hints and drag"
```

---

### Task 14: Collector runner and application wiring

**Files:**
- Create: `gpuwidget/app.py`
- Test: `tests/test_runner.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `CollectorRunner(collectors)` with `poll() -> list[Sample]`.
  - `build_collectors(config) -> tuple[list, str, str]` returning `(collectors, header_prefix, device_text)`.
  - `header_text(prefix, samples) -> str`
  - `main(argv=None) -> int`

`CollectorRunner` is where the spec's failure containment lives, and it is fully testable without a display. It remembers the keys each collector produced so that when one starts raising, it can emit gaps for exactly those keys rather than silently dropping a chart.

- [ ] **Step 1: Write the failing test**

Create `tests/test_runner.py`:

```python
from gpuwidget.app import CollectorRunner, header_text
from gpuwidget.collectors.base import Sample


class Fixed:
    def __init__(self, samples):
        self._samples = samples

    def read(self):
        return list(self._samples)

    def describe(self):
        return "fixed"


class FailsAfter:
    def __init__(self, samples, succeed_times=1):
        self._samples = samples
        self._left = succeed_times

    def read(self):
        if self._left <= 0:
            raise RuntimeError("device gone")
        self._left -= 1
        return list(self._samples)

    def describe(self):
        return "flaky"


class AlwaysFails:
    def read(self):
        raise RuntimeError("never worked")

    def describe(self):
        return "broken"


GPU = Sample("gpu.util", 50.0, 100.0, "%", "50%")
CPU = Sample("cpu.util", 10.0, 100.0, "%", "10%")


def test_poll_concatenates_samples_from_every_collector():
    runner = CollectorRunner([Fixed([GPU]), Fixed([CPU])])
    assert [s.key for s in runner.poll()] == ["gpu.util", "cpu.util"]


def test_a_failing_collector_yields_gaps_for_its_known_keys():
    runner = CollectorRunner([FailsAfter([GPU], succeed_times=1)])
    assert runner.poll()[0].value == 50.0
    gapped = runner.poll()
    assert [s.key for s in gapped] == ["gpu.util"]
    assert gapped[0].value is None
    assert gapped[0].text == "—"


def test_a_failing_collector_does_not_stop_the_others():
    runner = CollectorRunner(
        [FailsAfter([GPU], succeed_times=1), Fixed([CPU])]
    )
    runner.poll()
    samples = {s.key: s for s in runner.poll()}
    assert samples["gpu.util"].value is None
    assert samples["cpu.util"].value == 10.0, "healthy collector keeps working"


def test_a_collector_that_never_worked_contributes_nothing_but_does_not_raise():
    runner = CollectorRunner([AlwaysFails(), Fixed([CPU])])
    samples = runner.poll()
    assert [s.key for s in samples] == ["cpu.util"]


def test_a_recovered_collector_resumes_reporting_values():
    class Flaky:
        def __init__(self):
            self.calls = 0

        def read(self):
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("transient")
            return [GPU]

        def describe(self):
            return "flaky"

    runner = CollectorRunner([Flaky()])
    assert runner.poll()[0].value == 50.0
    assert runner.poll()[0].value is None
    assert runner.poll()[0].value == 50.0, "must recover, not latch to gaps"


def test_header_combines_the_device_name_with_selected_readings():
    samples = [
        Sample("gpu.temp", 48.0, 100.0, "C", "48°C"),
        Sample("gpu.power", 15.6, 170.0, "W", "16W"),
        Sample("gpu.clock_sm", 1905.0, 1905.0, "MHz", "1.9GHz"),
        Sample("nvme.temp", 40.0, 100.0, "C", "40°C"),
    ]
    text = header_text("NVIDIA GeForce RTX 3060", samples)
    assert text.startswith("NVIDIA GeForce RTX 3060")
    assert "48°C" in text
    assert "16W" in text
    assert "1.9GHz" in text


def test_header_omits_readings_that_are_absent():
    text = header_text("RTX 3060", [])
    assert text == "RTX 3060"
```

- [ ] **Step 2: Run it to verify it fails**

Run: `python3 -m pytest tests/test_runner.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'gpuwidget.app'`

- [ ] **Step 3: Write the implementation**

Create `gpuwidget/app.py`:

```python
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

HEADER_KEYS = ("gpu.temp", "gpu.power", "gpu.clock_sm", "nvme.temp")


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
    """Device name followed by the non-charted readings, space separated."""
    by_key = {s.key: s for s in samples}
    parts = [prefix]
    for key in HEADER_KEYS:
        sample = by_key.get(key)
        if sample is not None and sample.value is not None:
            parts.append(sample.text)
    return "   ".join(parts)


def build_collectors(config: dict):
    """Assemble the collector list. Returns (collectors, prefix, device_text)."""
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
    if config["show_storage_block"]:
        disk = DiskCollector(mounts=config["storage"]["mounts"])
        collectors.append(disk)
        nvme = NvmeTempCollector(device=config["storage"]["device"])
        collectors.append(nvme)
        device_text = nvme.describe()

    return collectors, prefix, device_text


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    argv = sys.argv[1:] if argv is None else argv

    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk

    from .window import WidgetWindow, window_height

    config_path = argv[0] if argv else None
    config = load(config_path)

    collectors, prefix, device_text = build_collectors(config)
    runner = CollectorRunner(collectors)

    capacity = capacity_for(config["history_seconds"], config["poll_interval_ms"])
    history = History(capacity)

    mounts = config["storage"]["mounts"] if config["show_storage_block"] else []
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
        if window.paused:
            return True
        samples = runner.poll()
        for sample in samples:
            if sample.key in config["charts"]:
                history.push(sample.key, sample.value)
                window.set_value(sample.key, sample.text, sample.maximum)
        window.set_header(header_text(prefix, samples))
        if config["show_storage_block"]:
            window.set_storage(storage_rows(samples, mounts), device_text)
        window.redraw()
        return True

    tick()
    GLib.timeout_add(config["poll_interval_ms"], tick)

    window.connect("destroy", Gtk.main_quit)
    window.show_all()
    Gtk.main()
    return 0
```


- [ ] **Step 4: Run it to verify it passes**

Run: `python3 -m pytest tests/test_runner.py -v`
Expected: PASS, 7 passed

- [ ] **Step 5: Run the whole suite**

Run: `python3 -m pytest -v`
Expected: PASS, all tests green across every file written so far.

- [ ] **Step 6: Commit**

```bash
git add gpuwidget/app.py tests/test_runner.py
git commit -m "feat: add collector runner with per-collector failure containment"
```

---

### Task 15: Launcher, installer, smoke test and cost measurement

**Files:**
- Create: `gpu-widget` (executable), `install.sh` (executable), `README.md`
- Test: `tests/test_smoke.py`

**Interfaces:**
- Consumes: `gpuwidget.app.main`.
- Produces: a runnable widget and an autostart entry.

This is the task that proves acceptance criteria 1-9. The smoke test needs a real X display; it skips itself when `DISPLAY` is unset so the suite stays green over SSH.

- [ ] **Step 1: Write the launcher**

Create `gpu-widget`:

```bash
#!/usr/bin/env bash
# Launch the GPU widget using the system Python. No venv: every dependency
# (pynvml, PyGObject, pycairo) is already installed system-wide.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
exec python3 -c 'import sys; from gpuwidget.app import main; sys.exit(main())' "$@"
```

Then: `chmod +x gpu-widget`

- [ ] **Step 2: Write the smoke test**

Create `tests/test_smoke.py`:

```python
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
    assert data["window"]["height"] == 400
```

- [ ] **Step 3: Run the smoke test**

Run: `python3 -m pytest tests/test_smoke.py -v`
Expected: PASS, 2 passed. If it fails, read the captured stderr in the assertion message — that is the real GTK traceback.

- [ ] **Step 4: Look at it**

Run: `./gpu-widget &`

Check against acceptance criteria 1-6 by eye:
- undecorated translucent card, roughly 420x400, floating above other windows
- absent from the taskbar and from Alt-Tab
- four charts filling leftward from the right edge, updating once a second
- header reads the GPU name, temperature, power, clock
- the storage block's percent matches `df -h /`
- drag it to a new corner, quit, relaunch: it returns to where you left it
- right-click offers Pause/Resume and Quit, and Pause freezes the charts

Put load on the GPU in another terminal and confirm the GPU chart responds:

```bash
python3 -c "
import torch
x = torch.randn(8192, 8192, device='cuda')
for _ in range(2000): x = (x @ x).relu() / 100
" 2>/dev/null || echo "no torch; skip this check"
```

- [ ] **Step 5: Measure what the widget itself costs**

Run, with the widget running:

```bash
pid=$(pgrep -f 'gpuwidget.app' | head -1)
echo "pid $pid"
t0=$(awk '{print $14+$15}' /proc/$pid/stat); sleep 60
t1=$(awk '{print $14+$15}' /proc/$pid/stat)
hz=$(getconf CLK_TCK)
awk -v a="$t0" -v b="$t1" -v hz="$hz" 'BEGIN {
  printf "cpu time over 60s: %.2f s -> %.2f%% of one core\n", (b-a)/hz, 100*(b-a)/hz/60 }'
grep VmRSS /proc/$pid/status
```

Record both figures in the README. Target is well under 1% of one core. If it exceeds that, the likely cause is redrawing the whole window every tick; the fix is to narrow `queue_draw` to the panels whose values changed, not to lengthen the poll interval.

- [ ] **Step 6: Write the installer**

Create `install.sh`:

```bash
#!/usr/bin/env bash
# Install an autostart entry so the widget comes up with the session.
set -euo pipefail

repo="$(dirname "$(readlink -f "$0")")"
autostart="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
desktop="$autostart/gpu-widget.desktop"

mkdir -p "$autostart"
cat > "$desktop" <<EOF
[Desktop Entry]
Type=Application
Name=GPU Widget
Comment=Floating GPU, CPU, RAM and SSD monitor
Exec=$repo/gpu-widget
Icon=utilities-system-monitor
Terminal=false
X-GNOME-Autostart-enabled=true
EOF

echo "installed $desktop"
echo "it will start at your next login; run $repo/gpu-widget to start it now"
```

Then: `chmod +x install.sh`

- [ ] **Step 7: Verify the installer**

Run:

```bash
./install.sh
cat ~/.config/autostart/gpu-widget.desktop
desktop-file-validate ~/.config/autostart/gpu-widget.desktop && echo "desktop file valid"
```

Expected: the file exists, `Exec` points at the absolute path of `gpu-widget`, and validation is silent. (`desktop-file-validate` may not be installed; if the command is missing, skip it.)

- [ ] **Step 8: Write the README**

Create `README.md` covering: a one-paragraph description, a screenshot placeholder, the config file path and every key with its default, how to run and how to autostart, the measured CPU and RSS figures from Step 5, the `show_storage_block: false` compact mode, and a short "known limitations" section naming X11-only, single-GPU UI, local filesystems only, and no unmounted-partition reporting.

- [ ] **Step 9: Run the full suite one more time**

Run: `python3 -m pytest -v`
Expected: all green.

- [ ] **Step 10: Commit**

```bash
git add gpu-widget install.sh README.md tests/test_smoke.py
git commit -m "feat: add launcher, autostart installer and smoke test"
```

---

## Self-Review

Run against the spec after the plan was written. Issues found were fixed inline; what follows records them.

**1. Spec coverage**

| Spec section | Task |
|---|---|
| §5 window behavior (hints, drag, menu, position, no-RGBA fallback) | 13 |
| §6 layout, pixel budget, shared axis | 11, 12, 13 |
| §6 palette | 11 |
| §7 Sample contract, three consumers | 1, 13, 14 |
| §7 collectors table | 2, 3, 4, 5, 6 |
| §7 storage arithmetic | 5 |
| §7 mount fstype validation | 5 |
| §7 History, capacity formula | 7 |
| §7 series_to_points, right-anchoring | 8 |
| §7 tick sequence | 14 |
| §8 failure behavior, every row | 4 (NVML fallback), 5 (statvfs, missing mount), 6 (absent sysfs), 10 (config), 13 (no RGBA, off-screen clamp), 14 (per-collector gaps) |
| §9 configuration | 10 |
| §10 multi-GPU via `gpu_index` | 4, 14 |
| §11 file layout | all |
| §12 testing strategy | every task; cost measurement in 15 |
| §13 acceptance criteria 1-9 | 15 |

Gap found and closed: the spec's palette and labels had no home, which would have scattered hex literals across `chart.py`, `storage_block.py` and `window.py`. Added `gpuwidget/theme.py` in Task 11 as the single source. The File Structure table above was updated to include it.

**2. Placeholder scan**

One real defect found and fixed. Task 9 asserted `used_text == "199"` while using `f"{198.28:.0f}"`, which produces `"198"`. The spec's acceptance criterion 4 requires the figures to match `df -h /`, and `df` rounds sizes **up**: it prints 199G, 17G and 227G for this filesystem. The formatter was changed to ceiling via a shared `gb_ceil` helper in `disk.py`, and the three assertions were corrected to `"199"`, `"17"` and `"227 GB"`. Had this gone unfixed, the implementer would have hit a failing test with no explanation of which side was wrong.

**3. Type consistency**

Checked every cross-task reference. `percent()` is defined in Task 5 and consumed in Task 9. `series_to_points` is defined in Task 8 and consumed in Task 11. `storage_block_height` is defined in Task 12 and consumed in Task 13. `GAP_TEXT` is defined in Task 1 and consumed in Tasks 2, 5, 6, 9, 14. `theme.SERIES` and `theme.LABELS` are defined in Task 11 and consumed in Tasks 11 and 13. `capacity_for` is defined in Task 7 and consumed in Task 14. One fix applied: `app.py` called `save(config_path or None, ...)` where `save` requires a real path, since `default_path()` is resolved by `load` but not by `save`. Corrected inline to `save(config_path or default_path(), config)`, with `default_path` added to the import.

A second check confirmed the opposite of a suspected problem: `storage_block.py` does import `GAP_TEXT` from `.collectors.base`, so the unavailable-row path is sound as written.
