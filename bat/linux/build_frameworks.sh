#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Framework Builds"
RUN_MODULE="scripts.download.frameworks.build_frameworks"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/_run.sh" "$@"
