#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Full Validation"
RUN_MODULE="scripts.tests.validate"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
