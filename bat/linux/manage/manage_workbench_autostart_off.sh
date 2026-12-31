#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Workbench Autostart Off"
RUN_MODULE="scripts.tools.maintenance.workbench_autostart"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --off "$@"
