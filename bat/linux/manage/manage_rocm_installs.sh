#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="ROCm Inventory"
RUN_MODULE="scripts.review.audit.windows.rocm_inventory"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
