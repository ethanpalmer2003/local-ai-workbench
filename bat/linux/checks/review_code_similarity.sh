#!/bin/sh
# Shell mirror of review_code_similarity.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Code Duplicates"
RUN_MODULE="scripts.review.checks.similarity --code"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
