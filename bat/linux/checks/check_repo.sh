#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Repository Review"
RUN_MODULE="scripts.review"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --all --push "$@"
