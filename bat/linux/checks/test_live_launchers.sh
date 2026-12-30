#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Live Launchers"
RUN_MODULE="scripts.tests.run"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --suite launchers "$@"
