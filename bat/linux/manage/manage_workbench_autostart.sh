#!/usr/bin/env bash
# Register the always-on workbench as a systemd user service at logon.
# It loads no model and starts no service by itself.
# KillMode=process keeps harness daemons and their sessions alive on a workbench restart.
set -euo pipefail
cd "$(dirname "$0")/../../.."
unit="$HOME/.config/systemd/user/ai-workbench.service"
mkdir -p "$(dirname "$unit")"
environment=""
wait_data=""
if [ -n "${AI_DATA_DIR:-}" ]; then
  environment="Environment=AI_DATA_DIR=$AI_DATA_DIR"
  wait_data="ExecStartPre=/bin/sh -c 'for i in \$(seq 1 60); do [ -d \"$AI_DATA_DIR\" ] && exit 0; sleep 1; done; exit 1'"
fi
cat > "$unit" <<EOF
[Unit]
Description=AI Workbench dashboard (loads nothing at startup)
After=default.target

[Service]
Type=simple
WorkingDirectory=$PWD
$wait_data
ExecStart=$PWD/.venv/bin/python -m scripts.launchers.workbench --no-browser --host 0.0.0.0
$environment
Restart=on-failure
RestartSec=5
KillMode=process

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now ai-workbench.service
echo "[OK] AI Workbench autostart enabled."
