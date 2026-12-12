# Probes

Probes are one of the three fundamental kinds of verification work here, alongside tests and
benchmarks:

- **Tests** (`scripts/tests/cases/` outside this folder) assert correctness without native work or
  with disposable output. Their runs land in the pruned temp tree.
- **Benchmarks** (`scripts/benchmarks/`) measure performance or task outcomes for comparison.
  Their evidence is permanent under `data/benchmarks/`.
- **Probes** (this folder) run live native checks: does a framework, device or model start, serve
  and answer? They are opt-in and expensive to repeat, so the last runs are permanent evidence
  under the test evidence root, bounded by the probe keep count and cited-run protection.

A case filed under a component folder (for example `audiocpp/` or `asr/`) can still be a probe by nature when
it needs live native work. It keeps its component home for its helpers, but new permanent probe
cases that name no single component belong here.
