#!/bin/sh
# Shell mirror of launch_workbench.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="AI Workbench"
RUN_MODULE="scripts.launchers.workbench"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --host 0.0.0.0 "$@"
