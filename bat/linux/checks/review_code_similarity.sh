#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Code Duplicates"
RUN_MODULE="scripts.review.checks.similarity --code"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
