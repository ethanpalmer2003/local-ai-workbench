#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Sync Python Environment"
RUN_MODULE="scripts.tools.maintenance.sync_python_env"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
