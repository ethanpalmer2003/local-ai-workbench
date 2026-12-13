#!/bin/sh
# Shell mirror of review_jscpd.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Duplicate Blocks (jscpd)"
RUN_MODULE="scripts.review.registries.jscpd_report"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
