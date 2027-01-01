# gpu-widget

A small always-on-top desktop widget for GNOME on X11 that charts live
NVIDIA GPU utilization, VRAM, CPU and RAM usage as scrolling time-series,
with a storage block below showing free SSD space and SSD temperature.
It is built for watching a machine-learning training run out of the
corner of your eye: a glance tells you whether the GPU is saturated, how
much VRAM is left, and whether the CPU is starving the data loader,
without switching windows or opening a terminal.

![The widget running: header with GPU name, temperature, power draw and clock; four stacked charts for GPU utilization, VRAM, CPU and RAM; the VRAM chart split by process; a shared time axis; and a storage line with the SSD's usage bar, free space and temperature](docs/screenshot.png)

*Running on the machine described under Requirements.*

## Requirements

Everything is already installed system-wide on a typical Ubuntu GNOME/X11
desktop with an NVIDIA driver:

- Python 3.10+
- PyGObject (GTK 3) and pycairo
- `pynvml` (for NVIDIA GPU stats)

No virtual environment, no `pip install`, no new dependencies. The
launcher runs the system `python3` directly.

Verified on: Ubuntu 22.04.5 LTS, GNOME Shell 42.9, X11 session, Python
3.10.12, GTK 3.24.33, pycairo 1.20.1, NVIDIA GeForce RTX 3060 12 GB
(driver 560.35.05).

## Running it

```bash
./gpu-widget
```

That's it — no build step. The script `cd`s to its own directory and
runs `gpuwidget.app.main()` with the system Python.

To stop it, right-click the widget and choose **Quit** (or just close the
process).

### A `gpu-widget` command on your PATH

To launch it from anywhere instead of from the checkout, symlink it into
`~/.local/bin` (already on `PATH` on a default Ubuntu install, which adds
the directory in `~/.profile` when it exists):

```bash
ln -sf "$PWD/gpu-widget" ~/.local/bin/gpu-widget
```

A symlink is enough — the launcher resolves itself with `readlink -f`
before `cd`-ing, so it finds the package no matter where it is invoked
from or what it is called. It also means `git pull` updates the command;
there is nothing to reinstall.

| Command | What it does |
|---|---|
| `gpu-widget` | Run in the foreground; Ctrl+C stops it. |
| `setsid gpu-widget &` | Run detached, so it survives closing the terminal. |
| `gpu-widget ~/other.json` | Use a different config file (see below). |
| `pkill -f gpuwidget.app` | Stop it from anywhere. |

`gpu-widget &` on its own backgrounds the process but still ties it to
the terminal, so closing the window takes the widget with it. Use
`setsid` if you want it to outlive the shell you started it from.

### Autostart at login

```bash
./install.sh
```

This writes `~/.config/autostart/gpu-widget.desktop` so the widget starts
automatically with your next GNOME session. Run `./gpu-widget` directly
if you want it running immediately without logging out.

If `~/.config/autostart/gpu-widget.desktop` already exists,
`install.sh` backs it up to `gpu-widget.desktop.bak` before overwriting
it, and prints that it did so. A silent overwrite felt like the wrong
default for a file that might not even be ours (some other autostart
entry could in principle collide at that exact filename); refusing
outright without a `--force` flag felt like unnecessary friction for the
common case of re-running the installer after an update. The backup is
a middle ground: the install always succeeds, and nothing is lost.

## Configuration

The config file lives at `~/.config/gpu-widget/config.json` (or
`$XDG_CONFIG_HOME/gpu-widget/config.json` if that variable is set). It is
created with defaults on first run, and a broken or invalid file is
repaired automatically — field by field where possible, so a single bad
value doesn't throw away the rest of your settings.

| Key | Default | Meaning |
|---|---|---|
| `poll_interval_ms` | `1000` | How often collectors are sampled and the charts redrawn, in milliseconds. |
| `history_seconds` | `120` | How much time the scrolling charts show. |
| `window.x`, `window.y` | `null`, `null` | Last saved window position. `null` means "not yet placed"; the widget then starts in the top-right corner of the work area. |
| `window.width` | `420` | Window width in pixels. |
| `window.height` | `434` | Window height in pixels (recomputed at startup from the chart/storage-block configuration; see below). |
| `opacity` | `0.97` | Card background alpha, used only when the desktop compositor supports RGBA (falls back to an opaque card otherwise). |
| `gpu_index` | `0` | Which NVIDIA GPU to monitor, for multi-GPU machines. |
| `charts` | `["gpu.util", "gpu.vram", "cpu.util", "mem.used"]` | Which series get their own scrolling chart panel, in order. |
| `show_storage_block` | `true` | Whether the storage block (free space + SSD temperature) is shown below the charts. |
| `storage.mounts` | `["/"]` | Which mount points get a row in the storage block. |
| `storage.device` | `"nvme0n1"` | Which block device's hwmon sensor to read for SSD temperature. |

`window.height` isn't a free value you can set to anything: it is
recomputed every launch from `chart_count`, `show_storage_block` and the
number of configured mounts, per the window's fixed pixel budget. Setting
`show_storage_block` to `false` drops the storage block and its 34
pixels, giving a compact 420×400 window with just the four charts and
header.

## What it looks like running

- An undecorated, translucent card, about 420×434 pixels, that floats
  above other windows and is absent from both the GNOME taskbar and
  Alt-Tab.
- A header with the GPU name, temperature, power draw and clock. The
  temperature turns orange at 80°C and red at 90°C.
- Four stacked charts (GPU utilization, VRAM, CPU, RAM) with the
  current value in large colored text, each filling in
  from the right edge and scrolling leftward once a second, sharing a
  single time axis (`-120s` / `-60s` / `now`).
- The VRAM chart is split into stacked colored layers, one for each of
  the three largest compute processes, with a legend naming them by
  folder, script and config (`my_run/train.py · big.yaml`). Desktop apps
  and everything else share a gray "other" layer. A process keeps its
  color while it runs, and stays listed as "ended" until it scrolls off.
- One storage line per configured mount: a usage bar and the free space
  (matching `df -h`'s rounded-up figure), plus the SSD temperature. The
  bar turns red at 90% full.
- Drag anywhere on the card to move it; its position is saved (debounced)
  and restored on the next launch.
- Right-click for a small menu: **Pause**/**Resume** (freezes/resumes the
  charts in place) and **Quit**.

## Measured cost

Measured with the widget running normally (default 1000 ms poll
interval, all four charts and the storage block enabled), using
`/proc/<pid>/stat` and `/proc/<pid>/status` over a 60-second window:

```
cpu time over 60s: 0.47 s -> 0.78% of one core
VmRSS: 62568 kB  (~61.1 MiB)
```

0.78% of one core is under the project's 1%-of-one-core target, so
no further optimization (narrowing `queue_draw` to only the panels whose
values changed) is needed at this time.

## Known limitations

- **X11 only.** `keep_above`, `skip_taskbar_hint` and the drag/position
  behavior all depend on X11 window-manager semantics; none of this is
  expected to work correctly under Wayland.
- **Single-GPU UI.** `gpu_index` lets you pick *which* GPU to monitor on
  a multi-GPU machine, but only one GPU's stats are shown at a time;
  there is no multi-GPU chart layout.
- **Local, mounted filesystems only.** The storage block reads free
  space via `statvfs`, which only works for mounts the kernel already
  knows about. Network filesystems (`nfs`, `nfs4`, `cifs`, `smb3`,
  `fuse.sshfs`, `ceph`, `glusterfs`, `afs`) are deliberately excluded at
  startup: `statvfs` on a hung network mount blocks indefinitely in the
  kernel, and that call runs on the GTK main-loop thread, so a configured
  network mount could freeze the entire widget rather than just degrade
  one row.
- **No unmounted-partition reporting.** A partition that isn't mounted
  (for example an unmounted Windows partition on a dual-boot machine)
  cannot be measured this way and simply doesn't appear; the widget does
  not mount anything on your behalf.
- **VRAM reads slightly high vs. `nvidia-smi`.** On this machine the
  widget's VRAM-used figure is about 356 MiB higher than
  `nvidia-smi`'s. This is expected: the NVML v1 query used here enforces
  `total == used + free`, which folds the driver's own reserved memory
  into "used" instead of reporting it separately the way `nvidia-smi`'s
  newer query does. It is not a bug and is not something this widget
  attempts to "fix" by itself.

## Development

Run the full test suite (collector logic, chart geometry, config
handling, etc. all run headless and don't need a display):

```bash
python3 -m pytest
```

`tests/test_smoke.py` additionally launches the real widget against a
real X display, including a regression test that the per-tick exception
guard in `gpuwidget.app.tick()` keeps the GLib main loop alive even when
a tick raises. These tests are skipped automatically when `DISPLAY` is
unset (e.g. over SSH), so the suite stays green headless.

### Rust version (in progress)

`src/` holds a Rust rewrite, "Gaugelet", that reads the same config file.
It can also be resized: drag a corner to scale the whole card, or one edge
to stretch the charts. The size is saved with the position.

The launcher and `install.sh` still run the Python widget. Test the Rust
one in an Ubuntu 22.04 container, which needs only Docker:

```bash
docker build -f docker/Dockerfile -t gaugelet-test .
docker run --rm gaugelet-test
```

That runs the format check, clippy, the unit tests and a smoke test, which
drives the real window with a mouse on a virtual X11 desktop: placement,
dragging, resizing, pause/resume, quit, and starting without a GPU. Add
`-v "$PWD/target/smoke:/out"` to keep its screenshots.

The GPU there is fake (`docker/nvidia-smi`). To try the widget on a real
one, copy the binary out on the Linux machine and run it on the desktop:

```bash
docker run --rm gaugelet-test cat target/release/gaugelet > /tmp/gaugelet
chmod +x /tmp/gaugelet
/tmp/gaugelet /tmp/gaugelet-dev.json
```
