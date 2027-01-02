#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Setup and Updates"
RUN_MODULE="src.download.update_all"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/_run.sh" --yes "$@"
