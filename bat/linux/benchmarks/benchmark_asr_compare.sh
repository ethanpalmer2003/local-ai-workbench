#!/bin/sh
# Shell mirror of benchmark_asr_compare.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="ASR Comparison"
RUN_MODULE="scripts.benchmarks.speech.asr.asr_resident_compare"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
