#!/bin/sh
# Shell mirror of benchmark_framework_compare.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Language practice comparison"
RUN_MODULE="scripts.benchmarks.language.framework_compare"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
