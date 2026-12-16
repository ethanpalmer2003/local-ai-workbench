#!/bin/sh
# Shell mirror of manage_cleanup_state.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Cleanup State"
RUN_MODULE="scripts.tools.maintenance.state_cleanup"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
