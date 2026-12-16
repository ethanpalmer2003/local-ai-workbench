#!/usr/bin/env bash
# Remove the workbench systemd user service registered by manage_workbench_autostart.sh.
set -euo pipefail
systemctl --user disable --now ai-workbench.service || true
rm -f "$HOME/.config/systemd/user/ai-workbench.service"
systemctl --user daemon-reload
echo "[OK] AI Workbench autostart removed."
