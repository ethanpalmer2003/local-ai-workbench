"""How many runs of one case stay on disk: the retention numbers every pruner and writer shares."""

# benchmark evidence is expensive to repeat, so a case keeps a short ladder of recent runs
KEEP_BENCHMARK_RUNS = 5
# probes keep the latest run and the one before it: current state plus one fallback to compare
# against when a probe turns. Ordinary test evidence is cheap to repeat
KEEP_PROBE_RUNS = 2
KEEP_TEST_RUNS = 1
# suite runs land in the temp tree on every invocation, so only the newest few per case stay
KEEP_SUITE_RUNS = 3
