#!/bin/sh
# Shell mirror of retest_working_llm_engines.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Retest working LLM engines"
RUN_MODULE="scripts.benchmarks.inference_engines.retest_llm_engines"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --set working "$@"
