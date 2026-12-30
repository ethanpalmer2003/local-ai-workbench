#!/bin/sh
# Shell mirror of launch_polystrata.bat. Keep RUN_TITLE and RUN_MODULE in parity with it.
RUN_TITLE="PolyStrata"
RUN_MODULE="scripts.launchers.polystrata_proxy"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
