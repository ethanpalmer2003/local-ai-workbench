#!/usr/bin/env bash
# Register the always-on workbench as a systemd user service at logon.
# It loads no model and starts no service by itself.
set -euo pipefail
cd "$(dirname "$0")/../../.."
unit="$HOME/.config/systemd/user/ai-workbench.service"
mkdir -p "$(dirname "$unit")"
cat > "$unit" <<EOF
[Unit]
Description=AI Workbench dashboard (loads nothing at startup)
After=default.target

[Service]
Type=simple
WorkingDirectory=$PWD
ExecStart=$PWD/.venv/bin/python -m scripts.launchers.workbench --no-browser --host 0.0.0.0
Restart=on-failure

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now ai-workbench.service
echo "[OK] AI Workbench autostart enabled."
