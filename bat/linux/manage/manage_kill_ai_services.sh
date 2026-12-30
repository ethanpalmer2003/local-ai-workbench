#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Stop C AI Services"
RUN_MODULE="scripts.launchers.kill_all_services"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --yes "$@"
