#!/bin/sh
# Shell mirror of review_handoff.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Handoff Bundle"
RUN_MODULE="scripts.review.tools.handoff"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
