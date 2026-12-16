#!/bin/sh
# Shell mirror of review_refresh_capability_matrix.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Capability Matrix"
RUN_MODULE="scripts.tools.reporting.capability_matrix"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
