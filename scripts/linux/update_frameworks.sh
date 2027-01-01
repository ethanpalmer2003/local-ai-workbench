#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Framework Updates"
RUN_MODULE="src.tools.stage_runner"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/_run.sh" src.download.frameworks.update_frameworks --stage-known frameworks --yes "$@"
