#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Model sync check"
RUN_MODULE="scripts.download.models.model_sync"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
