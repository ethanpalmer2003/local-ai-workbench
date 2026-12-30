#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="ASR Comparison"
RUN_MODULE="scripts.benchmarks.speech.asr.asr_resident_compare"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" "$@"
