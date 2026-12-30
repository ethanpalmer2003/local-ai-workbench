#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Model Downloads"
RUN_MODULE="scripts.download.models.download_models"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
