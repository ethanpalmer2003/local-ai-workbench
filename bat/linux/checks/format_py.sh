#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Python Format"
RUN_MODULE="scripts.review.tools.format_py"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
