#!/usr/bin/env bash
# Every check, inside the container.
set -euo pipefail
cargo fmt --check
cargo clippy --all-targets --offline --locked -- -D warnings
cargo test --offline --locked
docker/smoke.sh target/release/gaugelet
echo "ALL CHECKS PASSED"
