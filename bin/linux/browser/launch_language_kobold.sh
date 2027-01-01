#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="KoboldCpp Language Practice"
RUN_MODULE="src.launchers.koboldcpp.kobold"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../../../scripts/linux/_run.sh" --usage-profile shared --speech-engine audiocpp --practice-ui "$@"
