#!/bin/sh
# Shell mirror of test_full.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Full Validation"
RUN_MODULE="scripts.tests.validate"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
