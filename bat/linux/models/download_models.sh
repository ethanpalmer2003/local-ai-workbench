#!/bin/sh
# Shell mirror of download_models.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Model Downloads"
RUN_MODULE="scripts.download.models.download_models"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
