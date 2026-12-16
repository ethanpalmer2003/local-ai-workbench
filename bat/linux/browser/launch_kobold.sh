#!/bin/sh
# Shell mirror of launch_kobold.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="KoboldCpp Launcher"
RUN_MODULE="scripts.launchers.koboldcpp.kobold"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
