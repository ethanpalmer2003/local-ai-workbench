#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="SdCpp Browser UI"
RUN_MODULE="scripts.launchers.sdcpp.proxy"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --open-test "$@"
