#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Retest working LLM engines"
RUN_MODULE="scripts.benchmarks.inference_engines.retest_llm_engines"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --set working "$@"
