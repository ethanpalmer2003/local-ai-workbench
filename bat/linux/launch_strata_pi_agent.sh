#!/bin/sh
# Shell mirror of launch_strata_pi_agent.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Strata Pi"
RUN_MODULE="scripts.launchers.strata.strata_pi"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/_run.sh" "$@"
