#!/bin/sh
# Shell mirror of launch_language.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="llama.cpp Language Practice"
RUN_MODULE="scripts.launchers.llamacpp.language_practice"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
