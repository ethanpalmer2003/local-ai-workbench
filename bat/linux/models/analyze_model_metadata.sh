#!/bin/sh
# Shell mirror of analyze_model_metadata.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Model Metadata"
RUN_MODULE="scripts.download.models.analyze_model"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
