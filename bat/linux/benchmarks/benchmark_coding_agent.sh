#!/bin/sh
# Generated from the batch manifest. Edit the manifest instead.
RUN_TITLE="Coding Agent Benchmarks"
RUN_MODULE="scripts.benchmarks.coding_agent.shared.benchmark_agents"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --suite polyglot --tasks proverb --repeats 1 "$@"
