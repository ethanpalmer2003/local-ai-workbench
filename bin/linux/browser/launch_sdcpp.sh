#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="SdCpp Browser UI"
RUN_MODULE="src.launchers.sdcpp.proxy"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../../../scripts/linux/_run.sh" --open-test "$@"
