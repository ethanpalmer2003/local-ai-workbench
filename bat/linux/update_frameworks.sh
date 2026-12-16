#!/bin/sh
# Shell mirror of update_frameworks.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Framework Updates"
RUN_MODULE="scripts.tools.stage_runner"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/_run.sh" scripts.download.frameworks.update_frameworks --stage-known frameworks --yes "$@"
