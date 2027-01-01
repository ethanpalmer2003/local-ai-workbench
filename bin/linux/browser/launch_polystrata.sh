#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="PolyStrata"
RUN_MODULE="src.launchers.polystrata_proxy"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../../../scripts/linux/_run.sh" "$@"
