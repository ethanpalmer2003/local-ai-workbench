#!/bin/sh
# Shell mirror of manage_low_integrity.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Low Integrity Labels"
RUN_MODULE="scripts.tools.diagnostics.windows_low_integrity"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
