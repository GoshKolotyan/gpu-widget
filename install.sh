#!/usr/bin/env bash
# Install an autostart entry so the widget comes up with the session.
set -euo pipefail

repo="$(dirname "$(readlink -f "$0")")"
autostart="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
desktop="$autostart/gpu-widget.desktop"

mkdir -p "$autostart"

if [ -e "$desktop" ]; then
    backup="$desktop.bak"
    cp -f "$desktop" "$backup"
    echo "existing $desktop found; backed it up to $backup"
fi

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
