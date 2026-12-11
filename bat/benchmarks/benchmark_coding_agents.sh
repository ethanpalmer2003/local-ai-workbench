#!/bin/sh
# Shell mirror of benchmark_coding_agents.bat. Keep RUN_TITLE, RUN_MODULE and fixed arguments in parity with it.
RUN_TITLE="Coding Agent Benchmarks"
RUN_MODULE="scripts.benchmarks.coding_agents.shared.benchmark_agents"
export RUN_TITLE RUN_MODULE
exec "$(dirname "$0")/../_run.sh" --suite polyglot --tasks proverb --repeats 1
