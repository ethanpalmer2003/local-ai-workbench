#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="AI Workbench"
RUN_MODULE="scripts.launchers.workbench.launch"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
