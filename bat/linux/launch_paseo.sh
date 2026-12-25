#!/bin/sh
# Shell mirror of launch_paseo.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Paseo"
RUN_MODULE="scripts.launchers.coding_agent.paseo"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/_run.sh" "$@"
