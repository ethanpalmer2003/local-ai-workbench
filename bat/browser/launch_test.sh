#!/bin/sh
# Shell mirror of launch_test.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Speech Workspace Test"
RUN_MODULE="scripts.launchers.llamacpp.language_practice"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --ui test --test-mode off "$@"
