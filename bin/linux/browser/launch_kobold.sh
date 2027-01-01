#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="KoboldCpp Launcher"
RUN_MODULE="src.launchers.koboldcpp.kobold"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../../../scripts/linux/_run.sh" "$@"
