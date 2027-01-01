#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="llama.cpp Coding Agent"
RUN_MODULE="src.launchers.llamacpp.llamacpp_pi"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../../scripts/linux/_run.sh" "$@"
