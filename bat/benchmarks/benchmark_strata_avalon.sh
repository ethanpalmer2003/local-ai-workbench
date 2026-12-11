#!/bin/sh
# Shell mirror of benchmark_strata_avalon.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Strata vs Avalon"
RUN_MODULE="scripts.benchmarks.inference_engines.benchmark_strata_avalon"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
