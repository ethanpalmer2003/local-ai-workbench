#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Handoff Bundle"
RUN_MODULE="scripts.review.tools.handoff"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
