#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Model Metadata"
RUN_MODULE="scripts.download.models.analyze_model"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
