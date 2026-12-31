#!/bin/sh
# Shell mirror of launch_workbench.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="AI Workbench"
RUN_MODULE="scripts.launchers.workbench"
export RUN_TITLE RUN_MODULE
cd "$(dirname "$0")/../../.." || exit 1
mode=$(.venv/bin/python -m scripts.launchers.workbench --launch-mode)
if [ "$mode" = "headless" ]; then
  mkdir -p runs/temp
  nohup bat/linux/_run.sh --host 0.0.0.0 "$@" >> runs/temp/workbench-autostart.log 2>&1 &
  exit 0
fi
exec bat/linux/_run.sh --host 0.0.0.0 "$@"
