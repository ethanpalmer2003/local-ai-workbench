#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="KoboldCpp Language Practice (no model, llama.cpp)"
RUN_MODULE="scripts.launchers.koboldcpp.kobold"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --llm external --usage-profile shared --speech-engine audiocpp --practice-ui "$@"
