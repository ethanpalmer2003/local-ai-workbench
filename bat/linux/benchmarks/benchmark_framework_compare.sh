#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Language practice comparison"
RUN_MODULE="scripts.benchmarks.language.framework_compare"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
