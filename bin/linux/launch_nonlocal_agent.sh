#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Nonlocal Coding Agent"
RUN_MODULE="src.launchers.coding_agent.nonlocal_agent"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../../scripts/linux/_run.sh" "$@"
