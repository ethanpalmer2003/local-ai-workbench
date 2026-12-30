#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Llama Server Args"
RUN_MODULE="scripts.launchers.llamacpp.server_args"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
