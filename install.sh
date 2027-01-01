#!/usr/bin/env bash
# Build the widget, install it as ~/.local/bin/gaugelet and start it at login.
set -euo pipefail

repo="$(dirname "$(readlink -f "$0")")"
app="$HOME/.local/bin/gaugelet"
autostart="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
# The Python widget used this name too, so installing replaces its entry.
desktop="$autostart/gpu-widget.desktop"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

if command -v cargo >/dev/null && pkg-config --exists gtk+-3.0 2>/dev/null; then
    echo "building with Rust"
    cargo build --release --locked --manifest-path "$repo/Cargo.toml" --target-dir "$repo/target"
    cp "$repo/target/release/gaugelet" "$tmp/gaugelet"
elif command -v docker >/dev/null; then
    echo "building with Docker; the first time takes a few minutes"
    docker build -f "$repo/docker/Dockerfile" -t gaugelet-test "$repo"
    docker run --rm gaugelet-test cat target/release/gaugelet > "$tmp/gaugelet"
else
    echo "Building needs Docker, or Rust with libgtk-3-dev. See $repo/INSTALLATION.md" >&2
    exit 1
fi

mkdir -p "$(dirname "$app")" "$autostart"
install -m 755 "$tmp/gaugelet" "$app"
echo "installed $app"

cat > "$tmp/entry" <<EOF
[Desktop Entry]
Type=Application
Name=GPU Widget
Comment=Floating GPU, CPU, RAM and SSD monitor
Exec="$app"
Icon=utilities-system-monitor
Terminal=false
X-GNOME-Autostart-enabled=true
EOF
# Back up only a different entry, so reinstalling keeps the original backup.
if [ -e "$desktop" ] && ! cmp -s "$tmp/entry" "$desktop"; then
    cp -f "$desktop" "$desktop.bak"
    echo "backed up the existing login entry to $desktop.bak"
fi
install -m 644 "$tmp/entry" "$desktop"
echo "it will start at your next login; run $repo/gpu-widget to start it now"
