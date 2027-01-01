# gpu-widget

A small always-on-top desktop widget for GNOME on X11 that charts live
NVIDIA GPU utilization, VRAM, CPU and RAM usage as scrolling time-series,
with a storage block below showing free SSD space and SSD temperature.
It is built for watching a machine-learning training run out of the
corner of your eye: a glance tells you whether the GPU is saturated, how
much VRAM is left, and whether the CPU is starving the data loader,
without switching windows or opening a terminal.

![The widget running: header with GPU name, temperature, power draw and clock; charts for GPU utilization, VRAM, CPU and RAM; the VRAM chart split by process; a shared time axis; and a storage line with the SSD's usage bar and free space](docs/gaugelet.png)

*Running in the test container, with fake GPU data.*

The widget, named Gaugelet, is written in Rust. It replaces an older
[Python version](#the-python-version), which is still in this repository.

## Quick start

On Ubuntu 22.04 or newer, with an X11 session and either Docker or Rust:

```bash
./install.sh
./gpu-widget
```

`install.sh` builds the widget, installs it as `~/.local/bin/gaugelet` and
starts it at every login. To close it, right-click it and choose **Quit**.

[INSTALLATION.md](INSTALLATION.md) has the details: what to install first,
running it in the background, closing it from a terminal, updating and
uninstalling.

## What it looks like running

- An undecorated, slightly translucent card that floats above other windows
  and stays out of the taskbar.
- A header with the GPU name, temperature, power draw and clock. The
  temperature turns orange at 80°C and red at 90°C.
- Four stacked charts (GPU utilization, VRAM, CPU, RAM) with the current
  value, each filling in from the right edge and scrolling leftward once a
  second, sharing a single time axis (`−120s` / `−60s` / `now`).
- The VRAM chart is split into stacked colored layers, one for each of
  the three largest compute processes, with a legend naming them by
  folder, script and config (`my_run/train.py · big.yaml`). Desktop apps
  and everything else share a gray "other" layer. A process keeps its
  color while it runs, and stays listed as "ended" until it scrolls off.
- One storage line per configured mount: a usage bar and the free space
  (matching `df -h`'s rounded-up figure), plus the SSD temperature. The
  bar turns red at 90% full.
- Drag the card to move it. Drag a corner to scale all of it, or one edge
  to stretch the charts. Position and size are restored on the next launch.
- Right-click for a small menu: **Pause**/**Resume** (freezes/resumes the
  charts in place) and **Quit**.

## Configuration

The config file lives at `~/.config/gpu-widget/config.json` (or
`$XDG_CONFIG_HOME/gpu-widget/config.json` if that variable is set). It is
created with defaults on first run. A single invalid value falls back to
its default and the rest are kept. If the file is not valid JSON, the
widget runs with defaults and leaves the file alone for you to fix.
Changes take effect the next time the widget starts.

| Key | Default | Meaning |
|---|---|---|
| `poll_interval_ms` | `1000` | How often readings are taken and the charts redrawn, in milliseconds. |
| `history_seconds` | `120` | How much time the scrolling charts show. |
| `window.x`, `window.y` | `null`, `null` | Last saved window position. `null` means "not yet placed"; the widget then starts in the top-right corner of the work area. |
| `window.width` | `420` | Window width in pixels, at least 260. |
| `window.height` | fits the content | Window height in pixels. Used only when `window.resized` is `true`. |
| `window.resized` | `false` | Becomes `true` when you resize the widget. Set it to `false` to go back to a height that fits the content. |
| `opacity` | `0.97` | Card background alpha, used only when the desktop compositor supports RGBA (falls back to an opaque card otherwise). |
| `gpu_index` | `0` | Which NVIDIA GPU to monitor, for multi-GPU machines. |
| `charts` | `["gpu.util", "gpu.vram", "cpu.util", "mem.used"]` | Which series get their own scrolling chart panel, in order. |
| `show_storage_block` | `true` | Whether the storage block (free space + SSD temperature) is shown below the charts. |
| `storage.mounts` | `["/"]` | Which mount points get a row in the storage block. |
| `storage.device` | `"nvme0n1"` | Which block device's hwmon sensor to read for SSD temperature. |

## Known limitations

- **X11 only.** Staying on top, hiding from the taskbar and restoring the
  position all depend on X11 window-manager semantics; none of this is
  expected to work correctly under Wayland.
- **Single-GPU UI.** `gpu_index` lets you pick *which* GPU to monitor on
  a multi-GPU machine, but only one GPU's stats are shown at a time.
- **Local, mounted filesystems only.** Network filesystems are left out on
  purpose: reading the free space of a hung network mount can block
  forever, which would stop every chart from updating. Partitions that are
  not mounted do not appear either.
- **VRAM can read slightly high vs. `nvidia-smi`.** The driver's own
  reserved memory is counted as used, where newer versions of `nvidia-smi`
  report it separately.

## Development

Run every check in an Ubuntu 22.04 container, which needs only Docker:

```bash
docker build -f docker/Dockerfile -t gaugelet-test .
docker run --rm gaugelet-test
```

That runs the format check, clippy, the unit tests, the installer and a
smoke test, which drives the real window with a mouse on a virtual X11
desktop: placement, dragging, resizing, pause/resume, quit, and starting
without a GPU. Add `-v "$PWD/target/smoke:/out"` to keep its screenshots.
The GPU there is fake (`docker/nvidia-smi`).

With Rust and `libgtk-3-dev` installed, `cargo run -- /tmp/widget-dev.json`
runs the widget with separate settings, and `cargo test` runs the unit
tests.

## The Python version

The original widget is in `gpuwidget/`, as a fallback. It needs no build
step, only the system Python 3.10+ with PyGObject (GTK 3), pycairo and
`pynvml`:

```bash
./gpu-widget-python
```

It shares the config file with the Rust widget, so run only one at a time.
It cannot be resized, and it forgets a size set in the Rust widget. Its tests
run with `python3 -m pytest`; those that need a display are skipped when
`DISPLAY` is unset.
