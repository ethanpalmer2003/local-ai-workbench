#!/bin/sh
# Shell mirror of report_model_languages.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Model Languages"
RUN_MODULE="scripts.config.models.model_languages"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
