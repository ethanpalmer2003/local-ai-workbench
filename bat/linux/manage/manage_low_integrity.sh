#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Low Integrity Labels"
RUN_MODULE="scripts.review.audit.windows.low_integrity"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
