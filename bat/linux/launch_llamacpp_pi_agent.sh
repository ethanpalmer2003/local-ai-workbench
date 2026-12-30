#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Pi"
RUN_MODULE="scripts.launchers.llamacpp.llamacpp_pi"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/_run.sh" "$@"
