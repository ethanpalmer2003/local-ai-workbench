#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="CodeCharta Map"
RUN_MODULE="scripts.review.registries.codecharta --write"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
