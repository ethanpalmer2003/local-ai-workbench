#!/bin/sh
# Shell mirror of review_server_args.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Llama Server Args"
RUN_MODULE="scripts.launchers.llamacpp.server_args"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
