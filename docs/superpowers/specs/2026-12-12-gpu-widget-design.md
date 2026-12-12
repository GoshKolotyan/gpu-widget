# gpu-widget — Design

**Date:** 2026-12-12
**Status:** Approved, ready for implementation planning

## 1. Purpose

A always-on-top floating desktop widget for GNOME/X11 that shows live
NVIDIA GPU and system utilization as time-series charts. The driving use
case is watching a machine-learning training run: glance at a corner of
the screen and see whether the GPU is saturated, how much VRAM is left,
and whether the CPU is starving the data loader — without switching
windows or running a terminal command.

## 2. Target environment

Verified on the development machine before this design was written:

| Component | Value |
|---|---|
| OS | Ubuntu 22.04.5 LTS |
| Desktop | GNOME Shell 42.9, session type **X11** |
| GPU | NVIDIA GeForce RTX 3060 12 GB, driver 560.35.05 |
| Python | 3.10.12 (system) |
| GTK | 3.24.33 via PyGObject |
| cairo | pycairo 1.20.1 |
| NVML | `pynvml` importable, `nvmlSystemGetDriverVersion` returns 560.35.05 |
| Storage | One KINGSTON SNV2S1000G, 931.5 GB NVMe SSD |
| Root filesystem | `/dev/nvme0n1p5`, ext4, 227 GB, 93% full |
| SSD temperature | `/sys/class/nvme/nvme0/hwmon1/temp1_input`, reads 40 C |

The machine dual-boots: 698.6 GB of the SSD is an unmounted NTFS Windows
partition, and there is **no separate `/home`** — the home directory sits
on the 227 GB root filesystem. The system also has 31 snap `loop`
devices, which is why §7 validates configured mounts by filesystem type.

**Zero new dependencies.** Every library the widget needs is already
installed system-wide. No venv, no `pip install`, no npm tree.

## 3. Goals

1. Live charts for GPU utilization, VRAM, CPU, and system RAM over a
   rolling time window.
2. Behaves like a desktop widget, not an application window: no
   titlebar, no taskbar entry, no Alt-Tab entry, draggable from
   anywhere, sticky across workspaces, floats above other windows.
3. A storage block below the charts showing free space on the SSD in
   exact GB, matching what `df` reports, plus the drive's temperature.
4. Remembers its position between sessions and starts with the user's
   login session.
5. Negligible cost. A resource monitor that distorts what it measures is
   a defect.
6. Never crashes mid-run. A failure in one data source degrades that
   one chart and nothing else.

## 4. Non-goals (explicitly out of scope)

These were considered and declined during design. They are recorded so
they are not silently reintroduced during implementation:

- Per-process GPU/VRAM table
- Disk and network **throughput** (read/write MB/s, net up/down). This
  is distinct from the storage **capacity** block in §6, which is in
  scope: free space is a slow-moving number worth reading, whereas
  throughput would need another chart.
- Measuring unmounted partitions. `statvfs` works only on mounted
  filesystems, so the Windows NTFS partition cannot be reported without
  mounting it, which the widget will not do.
- SMART attributes, wear levelling or drive health beyond temperature
- Threshold alerts or desktop notifications
- Logging samples to disk (CSV/SQLite) or post-run analysis
- Multi-GPU user interface (see §10 for how the code stays open to it)
- A graphical settings dialog; configuration is a JSON file
- Wayland support (`keep_above` / `skip_taskbar` behave differently
  there); the target session is X11
- AMD or Intel GPU collectors

## 5. Window behavior

A single undecorated `Gtk.Window` that paints its entire surface itself.

| Property | Mechanism |
|---|---|
| No titlebar or borders | `set_decorated(False)`; rounded card drawn in cairo |
| Floats above windows | `set_keep_above(True)` |
| No taskbar / pager entry | `set_skip_taskbar_hint(True)`, `set_skip_pager_hint(True)` |
| Visible on every workspace | `stick()` |
| Translucent background | RGBA visual + `set_app_paintable(True)`, opacity from config |
| Drag from anywhere | `button-press-event` (button 1) -> `begin_move_drag()` |
| Context menu | `button-press-event` (button 3) -> `Gtk.Menu`: Pause/Resume, Quit |
| Position persistence | `configure-event`, debounced 500 ms, writes `window.x/y` to config |

Default geometry **420 x 400 px**. On first run, with no saved position,
the widget places itself 24 px from the top-right corner of the primary
monitor's work area.

If no compositing manager is available, the RGBA visual request returns
`None`; the widget then paints an opaque background instead of failing.

## 6. Layout

All charts are sampled on the same tick over the same time window, so the
time axis is drawn **once** at the bottom rather than repeated under each
chart. This is what allows four legible charts inside 320 px of height.

```
+------------------------------------------+
|  RTX 3060              48C  15W  1.9GHz  |  header      28
|                                          |
|  GPU Utilization                    99%  |  title       16
| 100|      ,--.   ,--------.  ,---------  |  plot        44
|  50|------'  `---'        `--'           |
|   0+-------------------------------------|
|  VRAM                        8.2/12.0 GB |              64
|  CPU                                14%  |              64
|  RAM                        11.4/31.1 GB |              64
|   -120s            -60s              now |  axis        16
|                                          |  gap         12
| STORAGE --------------------------------- |  label       14
|  /   [##################_]        93%    |  fs row      22
|      199 used . 17 free . 227 GB         |  detail      16
|  SSD  KINGSTON SNV2S1000G  931 GB  40C   |  device      16
+------------------------------------------+
```

Vertical budget, exact: `10` top padding + `28` header + `4 x 64` panels
+ `16` shared axis + `12` gap + `14` section label + `22` filesystem row
+ `16` detail line + `16` device line + `10` bottom padding = **400 px**.

The storage block sits below the shared time axis because the axis
belongs to the charts, while free space has no useful two-minute history:
it moves over hours, so a rolling chart of it would be a flat line.
The filesystem row carries a horizontal usage bar because percent-full is
the figure read at a glance; the exact GB numbers go on the detail line
below in the secondary text color. Numbers are right-aligned in fixed
columns so digits do not jitter as values change width.

The bar fills with the series color at 18% alpha below 90% and switches
to a warning hue at 90% and above, so a nearly-full disk is visible
without reading the number. Each additional configured mount adds a
further 38 px (one row plus one detail line).

Each 64 px panel is a 16 px title row (metric name left, current value
right-aligned) plus a 44 px plot area plus a 4 px gap. Each plot carries
its own y-scale labels (`0` / `50` / `100` for percentages, `0` / half /
total for byte metrics) and horizontal gridlines at the midpoint and top.

### Provisional palette

Dark card, one hue per series:

| Element | Value |
|---|---|
| Card background | `#14161A` at configured opacity |
| Gridlines | `#FFFFFF` at 8% alpha |
| Primary text | `#E6E8EC` |
| Secondary text | `#9AA0AA` |
| GPU utilization | `#76B900` |
| VRAM | `#4C9EF0` |
| CPU | `#F0A24C` |
| RAM | `#B07CF0` |

Series are stroked at 1.5 px with a fill of the same hue at 18% alpha.
This palette is a starting point: the `dataviz` skill must be loaded and
its contrast rules applied when `chart.py` is implemented, and these
values adjusted if they fail its checks.

## 7. Architecture

```
                GLib.timeout_add (1 Hz, configurable)
                            |
                            v
     +------------- app.py: tick() -------------+
     |          |          |         |         |
     v          v          v         v         v
 nvidia.py    cpu.py   memory.py  disk.py   nvme.py     collectors/
 (pynvml)  (/proc/stat)(meminfo) (statvfs)  (sysfs)
     |          |          |         |         |
     +----------+--> list[Sample] <--+---------+
                         |
                         v
                    history.py        deque(maxlen=N) per key
                         |
                         v
                    chart.py          queue_draw() -> cairo
```

Two rules make this structure worth having:

1. **`collectors/` never imports `gi`.** Collectors are plain functions
   over plain data, so they are unit-testable with no display and no GPU.
2. **`chart.py` never learns what a GPU is.** It draws a series against a
   scale. Adding a metric later touches one collector file plus one
   config line, not the rendering code.

### Module contracts

`collectors/base.py`:

```python
@dataclass(frozen=True)
class Sample:
    key: str            # "gpu.util", "cpu.util", ...
    value: float | None # None marks a gap (collector failed this tick)
    maximum: float      # full-scale value for the y-axis
    unit: str           # "%", "GiB", "C", "W", "MHz"
    text: str           # preformatted display string, e.g. "8.2/12.0 GB"

class Collector(Protocol):
    def read(self) -> list[Sample]: ...
    def describe(self) -> str: ...  # static label, e.g. "RTX 3060"
```

A collector may hold state between reads; the CPU collector must, since
utilization is a delta between two `/proc/stat` snapshots. `read()` is
allowed to raise; `app.py` is responsible for catching.

Every metric is a `Sample`, and there are three independent consumers of
the one stream: the `charts` config list selects which keys get a chart
panel, the header selects which keys render as text in the title row, and
the storage block selects which keys render as its rows. Temperature,
power, clock, and SSD temperature are therefore collected exactly like
charted metrics but appear only as text.

| Collector | Keys produced | Source |
|---|---|---|
| `NvidiaCollector` | `gpu.util`, `gpu.vram`, `gpu.temp`, `gpu.power`, `gpu.clock_sm` | `nvmlDeviceGetUtilizationRates`, `nvmlDeviceGetMemoryInfo`, `nvmlDeviceGetTemperature`, `nvmlDeviceGetPowerUsage`, `nvmlDeviceGetClockInfo` |
| `CpuCollector` | `cpu.util` | `/proc/stat` first line; busy delta / total delta vs. previous read |
| `MemoryCollector` | `mem.used` | `/proc/meminfo`; used = `MemTotal - MemAvailable` |
| `DiskCollector` | `disk.used:<mount>`, `disk.avail:<mount>` | `os.statvfs(mount)`, one call per configured mount per tick |
| `NvmeTempCollector` | `nvme.temp` | glob `/sys/class/nvme/<dev>/hwmon*/temp1_input`, millidegrees |

### Storage arithmetic

These formulas are fixed by this spec because the obvious ones are wrong
and would make the widget disagree with `df`, which reads as a bug:

| Quantity | Formula | On the dev machine |
|---|---|---|
| total | `f_blocks * f_frsize` | 226.06 GiB |
| used | `(f_blocks - f_bfree) * f_frsize` | 198.28 GiB |
| avail | `f_bavail * f_frsize` | 16.22 GiB |
| percent | `ceil(100 * used / (used + avail))` | 93% |

`used` must derive from `f_bfree`, **not** `f_bavail`. The difference is
the 11.55 GiB of root-reserved blocks on this filesystem; using
`f_bavail` would overstate usage by 5% and disagree with `df`. Likewise
`percent` is taken over `used + avail`, not over `total`, and rounded up
— that is what `df` does, and `df` is the reference the user will check
against. Note that `used + avail != total` by design.

The device line's model string and capacity come from
`/sys/block/<dev>/device/model` and `/sys/block/<dev>/size`, read once at
startup since neither changes.

Configured mounts are validated at startup: any mount whose filesystem
type is in `{tmpfs, devtmpfs, squashfs, overlay, efivarfs, autofs}` is
skipped with a logged warning. This keeps the 31 snap `loop` mounts out
of the block, and it also excludes network filesystems, whose `statvfs`
can block indefinitely and would freeze the UI thread.

Unit conversions belong in the collectors: NVML reports power in
milliwatts and memory in bytes; `Sample.value` carries watts and GiB.

`history.py`:

```python
class History:
    def __init__(self, capacity: int) -> None: ...
    def push(self, key: str, value: float | None) -> None: ...
    def series(self, key: str) -> Sequence[float | None]: ...
```

One `deque(maxlen=capacity)` per key, created on first push. Capacity is
`ceil(history_seconds * 1000 / poll_interval_ms)` — 120 samples at the
defaults.

`chart.py` separates geometry from painting, because geometry is the part
worth testing:

```python
def series_to_points(
    values: Sequence[float | None],
    maximum: float,
    width: float,
    height: float,
    capacity: int,
) -> list[list[tuple[float, float]]]:
    """Map a series to plot-space polylines, split at gaps."""
```

Returning a list of polylines (rather than one list with `None` holes)
means a gap renders as a break in the line, and the drawing code just
strokes each run.

Series are **right-anchored**: the newest sample maps to the right edge,
because the shared axis labels that edge `now`. Before the buffer fills,
the plot is blank on the left and the line grows leftward over the first
two minutes. Anchoring a partial series on the left would place the
newest sample mid-chart and contradict the time labels.

`ChartPanel(Gtk.DrawingArea)` renders one title row plus one plot from a
`History` key. `window.py` owns the header, the panel stack, the shared
axis strip, dragging, the context menu, and position persistence.
`app.py` wires collectors to history to panels, owns the `GLib` timer and
the pause flag.

### Tick sequence

On each timer fire, if not paused: call `read()` on each collector,
push every returned `Sample` into history, update the header text, call
`queue_draw()` on each panel, return `True` to stay scheduled.

NVML calls take microseconds, and the `/proc` reads, the `statvfs` call
and the sysfs temperature read are each a handful of syscalls on local
filesystems. The whole tick is therefore far cheaper than the 40–60 ms
that spawning `nvidia-smi` costs — which is why `pynvml` is the primary
source rather than parsing CSV from a subprocess.

## 8. Failure behavior

| Failure | Behavior |
|---|---|
| A collector raises during a tick | Catch per collector; push `value=None` for that collector's keys; its value text shows `—`; its chart shows a gap; all other charts keep updating; the tick loop stays scheduled |
| `pynvml` init fails at startup | Fall back to a `nvidia-smi --query-gpu=... --format=csv,noheader,nounits` subprocess collector exposing the same keys |
| Both NVML and `nvidia-smi` fail | Run with CPU and RAM only; GPU panels render a flat "unavailable" state; the widget still starts |
| Config file missing | Write a default config and continue |
| Config file corrupt or has bad types | Log a warning, fall back to defaults for the invalid fields, rewrite a clean file, continue |
| No RGBA visual available | Opaque background |
| A configured mount is missing or unmounted | Skipped at startup with a warning; remaining mounts still render |
| SSD temperature sysfs path absent | Device line omits the temperature; the rest of the line still renders |
| `statvfs` raises mid-run (filesystem unmounted while running) | That mount's row shows `—`; other rows and all charts keep updating |
| Saved position is off-screen (monitor unplugged) | Clamp to the primary monitor work area |

The common thread: startup problems degrade features, and runtime
problems degrade a single chart. Neither terminates the process.

## 9. Configuration

`~/.config/gpu-widget/config.json`:

```json
{
  "poll_interval_ms": 1000,
  "history_seconds": 120,
  "window": { "x": null, "y": null, "width": 420, "height": 400 },
  "opacity": 0.88,
  "gpu_index": 0,
  "charts": ["gpu.util", "gpu.vram", "cpu.util", "mem.used"],
  "show_storage_block": true,
  "storage": { "mounts": ["/"], "device": "nvme0n1" }
}
```

`x`/`y` of `null` mean "not yet positioned" and trigger the default
top-right placement. `charts` is an ordered list of keys; the window
builds one panel per entry, so reordering or dropping a chart is a config
edit. Changing `window.height` is the user's responsibility to keep
consistent with the number of charts. `storage.mounts` is an ordered list
of mount points, defaulting to the single root filesystem; each extra
entry adds 38 px that the user must add to `window.height` themselves.
Setting `show_storage_block` to `false` drops the block and its 80 px,
restoring the compact 420 x 320 form.

## 10. Multi-GPU

`NvidiaCollector` takes a device index and the config exposes
`gpu_index`, so a second GPU is reachable without touching the
collector. The UI renders one GPU only. Supporting several at once needs
a tab strip or a taller window, which is a UI decision deferred until
there is a second GPU to test against.

## 11. File layout

```
gpu-widget/
├── README.md
├── install.sh                  writes ~/.config/autostart/gpu-widget.desktop
├── gpu-widget                  executable launcher
├── gpuwidget/
│   ├── __init__.py
│   ├── app.py
│   ├── config.py
│   ├── history.py
│   ├── chart.py
│   ├── window.py
│   └── collectors/
│       ├── __init__.py
│       ├── base.py             Sample, Collector protocol
│       ├── nvidia.py           NvidiaCollector + nvidia-smi fallback
│       ├── cpu.py              CpuCollector
│       ├── memory.py           MemoryCollector
│       ├── disk.py             DiskCollector + fstype validation
│       └── nvme.py             NvmeTempCollector
├── tests/
│   ├── fixtures/
│   │   ├── proc_stat_t0
│   │   ├── proc_stat_t1
│   │   ├── proc_meminfo
│   │   ├── proc_mounts          for fstype validation
│   │   └── nvme_temp1_input
│   ├── test_cpu.py
│   ├── test_memory.py
│   ├── test_disk.py
│   ├── test_nvme.py
│   ├── test_nvidia.py
│   ├── test_history.py
│   ├── test_chart_geometry.py
│   └── test_storage_block.py
└── docs/superpowers/specs/2026-12-12-gpu-widget-design.md
```

## 12. Testing strategy

Test-driven, with seams placed so the majority of tests need neither a
GPU nor a display.

- **`test_cpu.py`** — two fixture `/proc/stat` snapshots with
  hand-computed jiffy deltas assert an exact utilization percentage;
  a first read with no previous snapshot yields `value=None`.
- **`test_memory.py`** — fixture `/proc/meminfo` asserts
  `MemTotal - MemAvailable` in GiB and the formatted `text`.
- **`test_nvidia.py`** — `pynvml` mocked; asserts key set, milliwatts to
  watts, bytes to GiB, and that a raising NVML call propagates so
  `app.py` can convert it to a gap.
- **`test_disk.py`** — a fake `statvfs` result built from this machine's
  real block counts asserts `used == 198.28 GiB`, `avail == 16.22 GiB`
  and `percent == 93`, matching the `df` output recorded in §7. A
  regression test asserts `used` is **not** computed from `f_bavail`,
  since that is the mistake the §7 table exists to prevent. Separate
  cases cover `f_bavail == 0` (full disk: percent 100, no zero division)
  and a mount whose fstype is `squashfs` being skipped.
- **`test_nvme.py`** — a fixture file containing `40000` yields 40.0 C;
  an absent glob yields `None` rather than raising.
- **`test_history.py`** — eviction at capacity, interleaved keys,
  `None` gaps preserved in order.
- **`test_chart_geometry.py`** — `series_to_points` for a full series, a
  partial series (asserting right-anchoring: the newest sample lands on
  the right edge and the unfilled left portion stays empty), a series
  with an interior gap splitting into two polylines, an all-`None`
  series, and `maximum=0` not dividing by zero.
- **`test_storage_block.py`** — the block's text layout is a pure
  function from samples to formatted rows; assert fixed-column alignment
  holds when a value's digit count changes, that the usage bar switches
  to the warning hue at exactly 90%, and that a missing sample renders
  `—` instead of raising.
- **Smoke test** — launch on the real X11 display, confirm the window
  realizes undecorated and above, let it tick three times, exit cleanly.
- **Cost measurement** — sample the widget's own CPU time over 60 s of
  running; record the number in the README. Target well under 1% of one
  core.

## 13. Acceptance criteria

1. `./gpu-widget` opens a 420x400 undecorated translucent window above
   other windows, absent from the taskbar and Alt-Tab, visible on all
   workspaces.
2. Four charts update once per second with a 120-second rolling window;
   GPU utilization visibly tracks real load.
3. The header shows GPU name, temperature, power draw, and SM clock.
4. The storage block shows the root filesystem's usage bar and percent,
   its used / available / total in GB, and the SSD model, capacity and
   temperature. The percent and GB figures match `df -h /` exactly.
5. Dragging anywhere moves it; the position is restored after quit and
   relaunch.
6. Right-click offers Pause/Resume and Quit, and Pause freezes the
   charts while leaving the window responsive.
7. Killing NVML access (simulated in tests) leaves CPU and RAM charts
   updating.
8. `./install.sh` makes the widget start on login.
9. Test suite passes; measured self-CPU cost is recorded in the README.
