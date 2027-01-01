#!/usr/bin/env bash
# Every check, inside the container.
set -euo pipefail
cargo fmt --check
cargo clippy --all-targets --offline --locked -- -D warnings
cargo test --offline --locked

# Install over an old login entry, twice, then test what was installed.
HOME=$(mktemp -d); export HOME; unset XDG_CONFIG_HOME
entry=$HOME/.config/autostart/gpu-widget.desktop
if ./gpu-widget 2>/dev/null; then echo "FAIL launcher ran without an install"; exit 1; fi
mkdir -p "$(dirname "$entry")"; echo old > "$entry"
./install.sh; ./install.sh
[ "$(cat "$entry.bak")" = old ] || { echo "FAIL old login entry backup"; exit 1; }
grep -qx "Exec=\"$HOME/.local/bin/gaugelet\"" "$entry" || { echo "FAIL login entry"; exit 1; }
echo "ok   installer"

docker/smoke.sh ./gpu-widget
echo "ALL CHECKS PASSED"
