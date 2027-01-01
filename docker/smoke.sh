#!/usr/bin/env bash
# Drive the real widget with a mouse on a virtual X11 desktop, using a fake GPU.
# Screenshots go to $OUT (default /out).
set -euo pipefail

app=$(realpath "$1")
here=$(dirname "$(realpath "$0")")
out=${OUT:-/out}
tmp=$(mktemp -d)
mkdir -p "$out"
trap 'kill $(jobs -p) 2>/dev/null || true; rm -rf "$tmp"' EXIT

ok() { echo "ok   $*"; }
die() { echo "FAIL $*" >&2; import -window root "$out/failure.png" || true; exit 1; }
# Retry a check for up to 10 s, so slow machines do not cause false failures.
await() {
    local what=$1; shift
    for _ in $(seq 100); do "$@" 2>/dev/null && { ok "$what"; return; }; sleep 0.1; done
    die "$what"
}

export DISPLAY=:9 GDK_BACKEND=x11 FAKE_GPU_JOBS=$tmp/jobs
unset WAYLAND_DISPLAY
# Without -noreset, Xvfb restarts when the first probe disconnects and kills openbox.
Xvfb :9 -noreset -screen 0 1000x800x24 >/dev/null 2>&1 &
display_ready() { xdpyinfo >/dev/null; }
await "display is up" display_ready
openbox >/dev/null 2>&1 &
wm_ready() { xprop -root _NET_SUPPORTING_WM_CHECK | grep -q 'window id'; }
await "window manager is up" wm_ready

# Two real processes, so the widget reads real /proc entries for its labels.
mkdir -p "$tmp/my_run/scripts" "$tmp/other_run"
echo 'import time; time.sleep(600)' | tee "$tmp/my_run/scripts/train.py" > "$tmp/other_run/eval.py"
(cd "$tmp/my_run" && exec python3 scripts/train.py --config configs/big.yaml) &
echo "$!, 5120" > "$tmp/jobs"
(cd "$tmp/other_run" && exec python3 eval.py --ckpt=e99.pt) &
echo "$!, 2048" >> "$tmp/jobs"

config=$tmp/config.json
# Docker bind-mounts /etc/hosts from a real disk; "/" is an overlay, which is skipped.
echo '{"poll_interval_ms":200,"history_seconds":10,"storage":{"mounts":["/etc/hosts"]}}' > "$config"

start() {
    "$app" "$config" & pid=$!
    await "window opens ($1)" found
}
found() { win=$(xdotool search --onlyvisible --name '^Gaugelet$') && [ -n "$win" ]; }
shot() { import -window "$win" "$1"; }
# The status dot: mint while running, amber while paused.
dot() { shot "$tmp/dot.png"; [ "$(convert "$tmp/dot.png" -format '%[hex:u.p{18,19}]' info: | cut -c1-6)" = "$1" ]; }
position() { python3 -c 'import json,sys; w=json.load(open(sys.argv[1]))["window"]; print(w["x"], w["y"])' "$config"; }
at() { [ "$(position)" = "$1" ]; }
window_at() { local X Y; eval "$(xdotool getwindowgeometry --shell "$win" | grep -E '^[XY]=')"; [ "$X $Y" = "$1" ]; }
menu() { # pick the Nth item of the right-click menu
    xdotool mousemove --window "$win" 200 200 click 3; sleep 0.4
    for _ in $(seq "$1"); do xdotool key Down; sleep 0.1; done
    xdotool key Return
}
exited() { ! kill -0 "$pid"; }

PATH=$here:$PATH start "with GPU"
await "running dot is mint" dot 61DFB3
await "starts at the top right" window_at "556 24"
for hint in ABOVE SKIP_TASKBAR SKIP_PAGER; do
    has_hint() { xprop -id "$win" _NET_WM_STATE | grep -q "_NET_WM_STATE_$hint"; }
    await "window hint $hint" has_hint
done
# Openbox reports a sticky window as being on desktop 0xFFFFFFFF.
sticky() { xprop -id "$win" _NET_WM_DESKTOP | grep -q '= 4294967295'; }
await "on every workspace" sticky
sleep 5
shot "$out/widget.png"

xdotool mousemove --window "$win" 200 200 mousedown 1
for _ in $(seq 10); do xdotool mousemove_relative -- -20 10; sleep 0.03; done
xdotool mouseup 1
await "drag moves the window" window_at "356 124"
await "drag saves the position" at "356 124"

menu 1
await "menu pauses" dot FFBC65
shot "$out/paused.png"; sleep 1; shot "$tmp/later.png"
[ "$(compare -metric AE "$out/paused.png" "$tmp/later.png" null: 2>&1)" = 0 ] || die "charts freeze while paused"
ok "charts freeze while paused"
menu 1
await "menu resumes" dot 61DFB3
shot "$tmp/a.png"; sleep 1; shot "$tmp/b.png"
[ "$(compare -metric AE "$tmp/a.png" "$tmp/b.png" null: 2>&1)" != 0 ] || die "charts move after resuming"
ok "charts move after resuming"
# Drag from a point inside the window by DX DY, in ten steps.
drag() {
    xdotool mousemove --window "$win" "$1" "$2" mousedown 1
    for _ in $(seq 10); do xdotool mousemove_relative -- "$(($3 / 10))" "$(($4 / 10))"; sleep 0.03; done
    xdotool mouseup 1
}
size_is() { local WIDTH HEIGHT; eval "$(xdotool getwindowgeometry --shell "$win" | grep -E '^(WIDTH|HEIGHT)=')"; [ "$WIDTH $HEIGHT" = "$1" ]; }
saved_size() { [ "$(python3 -c 'import json,sys; w=json.load(open(sys.argv[1]))["window"]; print(w["width"], w["height"], w["resized"])' "$config")" = "$1" ]; }
await "starts at its natural size" size_is "420 439"
await "moving does not count as resizing" saved_size "420 439 False"
drag 415 434 200 200
await "corner drag resizes" size_is "620 639"
await "resize keeps the position" window_at "356 124"
sleep 0.5; shot "$out/large.png"
drag 618 300 -200 0
await "right edge drag changes only the width" size_is "420 639"
sleep 0.5; shot "$out/tall.png"
drag 415 634 -400 -400
await "stops at the minimum size" size_is "260 308"
sleep 0.5; shot "$out/small.png"
drag 255 303 240 180
await "grows back" size_is "500 488"
await "saves the size" saved_size "500 488 True"

menu 2
await "menu quits" exited
wait "$pid" || die "clean exit status"

start "without GPU"
await "position is restored" window_at "356 124"
await "size is restored" size_is "500 488"
sleep 1
shot "$out/no-gpu.png"
menu 2
await "quits without GPU" exited
wait "$pid" || die "clean exit status without GPU"
echo "SMOKE PASSED"
