#!/bin/sh
# Shell mirror of review_codecharta.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="CodeCharta Map"
RUN_MODULE="scripts.review.registries.codecharta --write"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
