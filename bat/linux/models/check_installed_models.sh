#!/bin/sh
# Shell mirror of check_installed_models.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Model sync check"
RUN_MODULE="scripts.download.models.model_sync"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
