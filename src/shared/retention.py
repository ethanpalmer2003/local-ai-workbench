"""How many runs of one case stay on disk: the retention numbers every pruner and writer shares.

Benchmark evidence is expensive to repeat, so a case keeps a short ladder of recent runs. Probes
keep the latest run and the one before it: current state plus one fallback to compare against when a
probe turns. Ordinary test evidence is cheap to repeat. Suite runs land in the temp tree on every
invocation, so only the newest few per case stay.
"""

KEEP_BENCHMARK_RUNS = 5
KEEP_PROBE_RUNS = 2
KEEP_TEST_RUNS = 1
KEEP_SUITE_RUNS = 3
