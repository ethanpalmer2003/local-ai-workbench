#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Cleanup State"
RUN_MODULE="scripts.tools.maintenance.state_cleanup"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
