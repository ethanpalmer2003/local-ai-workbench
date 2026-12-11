#!/bin/sh
# Shell mirror of test_live_backends.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Live Backends"
RUN_MODULE="scripts.tests.run"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --suite backends "$@"
