#!/bin/sh
# Shell mirror of manage_kill_ai_services.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Stop C AI Services"
RUN_MODULE="scripts.launchers.kill_all_services"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --yes "$@"
