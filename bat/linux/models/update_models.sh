#!/bin/sh
# Shell mirror of update_models.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Model Updates"
RUN_MODULE="scripts.download.models.update_models"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
