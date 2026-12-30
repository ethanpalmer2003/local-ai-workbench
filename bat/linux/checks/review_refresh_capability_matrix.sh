#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Capability Matrix"
RUN_MODULE="scripts.tools.reporting.capability_matrix"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
