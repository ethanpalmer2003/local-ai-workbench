#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Duplicate Blocks (jscpd)"
RUN_MODULE="scripts.review.registries.jscpd_report"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
