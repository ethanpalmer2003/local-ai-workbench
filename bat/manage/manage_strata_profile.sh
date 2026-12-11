#!/bin/sh
# Shell mirror of manage_strata_profile.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Strata Profile Links"
RUN_MODULE="scripts.tools.diagnostics.windows_strata_profile"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
