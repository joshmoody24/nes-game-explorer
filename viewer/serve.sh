#!/usr/bin/env bash
# Starts (or restarts) the exploration viewer as a user service on port 8765, under a 4G memory cap.
# Logs: journalctl --user -u explorer-viewer. Stop: systemctl --user stop explorer-viewer.
set -euo pipefail
cd "$(dirname "$0")/.."
systemctl --user stop explorer-viewer 2>/dev/null || true
systemctl --user reset-failed explorer-viewer 2>/dev/null || true
systemd-run --user --unit=explorer-viewer --working-directory="$PWD" -p MemoryMax=4G -p MemorySwapMax=0 -p Nice=10 \
  "$(command -v nix)" develop -c python -u -m viewer.server
