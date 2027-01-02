# Probes

Probes are one of the three fundamental kinds of verification work here, alongside tests and
benchmarks:

- **Tests** (`src/tests/cases/` outside this folder) assert correctness without native work or
  with disposable output. Their runs land in `runs/temp/test-runs/` under the single temp home
  `runs/temp/`. This folder is the retained-evidence folder. Moving a case here makes its runs
  permanent. Moving it out makes them temp. No per-test flag exists.
- **Benchmarks** (`src/benchmarks/`) measure performance or task outcomes for comparison.
  Their evidence is permanent under `data/benchmarks/`.
- **Probes** (this folder) run live native checks: does a framework, device or model start, serve
  and answer? They are opt-in and expensive to repeat, so the last runs are permanent evidence
  under the test evidence root, bounded by the probe keep count and cited-run protection.

Live cases that used to sit under their component folders (`audiocpp/`, `asr/`, `koboldcpp/`,
`llamacpp/`, `suites/`) now live here by nature. Component folders keep only model-free unit tests
and the helpers those imports need. Retention is the latest run plus the one before it, with cited
runs exempt.

- `src/tests/cases/probes/workbench_vram.py` measures workbench combination VRAM, runs the
  chat-then-image flow when LLM and image are active, and with `--defaults` measures generation peaks
  for the plain workbench defaults, excluding video. Its default probe is the standard default-table
  row on Windows and Linux. comparison probes never replace that row.
