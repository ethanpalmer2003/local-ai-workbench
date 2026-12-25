#!/bin/sh
# Shell mirror of launch_nonlocal_agent.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Nonlocal Coding Agent"
RUN_MODULE="scripts.launchers.coding_agent.nonlocal_agent"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/_run.sh" "$@"
