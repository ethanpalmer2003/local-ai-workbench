#!/bin/sh
# Shell mirror of launch_sdcpp.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="SdCpp Browser UI"
RUN_MODULE="scripts.launchers.sdcpp.proxy"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --open-test "$@"
