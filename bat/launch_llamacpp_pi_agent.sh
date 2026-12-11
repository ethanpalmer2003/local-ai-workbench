#!/bin/sh
# Shell mirror of launch_llamacpp_pi_agent.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Pi"
RUN_MODULE="scripts.launchers.llamacpp.llamacpp_pi"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/_run.sh" "$@"
