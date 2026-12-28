# Benchmarks

Benchmark runners and timing support live here, separate from correctness tests in `scripts/tests`.

## Areas and references

- Cross-engine LLM runs: [inference_engines](inference_engines/README.md).
- Comparison dimensions: [COMPARISON-VECTORS.md](COMPARISON-VECTORS.md).
- Measured engine ranking: [CODING-ENGINE-RANKING.md](CODING-ENGINE-RANKING.md).
- Measured tables: [MODEL-COMPARISONS.md](MODEL-COMPARISONS.md).
### Exercises and areas

- Coding agents: [coding_agent](coding_agent/README.md).
- Injected-defect repair: [bug_hunt](bug_hunt/README.md).
- Feature implementation: [feature_impl](feature_impl/README.md).
- Area guides: [ASR](speech/asr/README.md), [KoboldCpp](koboldcpp/README.md), [language practice](language/README.md), [llama.cpp](llamacpp/README.md) and [shared timing](shared/README.md).

## Measurement contract

- `shared/benchmark.py` provides timing across ASR, TTS, language models and images. Adapters handle loading, request protocols and cleanup.
- Record startup, load, warmup, measured requests and cleanup as separate phases. Keep input preparation and artifact writing outside timed callbacks where possible.
- Only completed resident request rows qualify for request summaries. Warmup, model loading, failures and cold probes stay separate.

### Evidence

- `shared/provenance.py` records what changed for every long run. `shared/preflight.py` checks live prerequisites.
- The [model metadata guide](../download/models/METADATA.md) covers declared versus measured model metadata. Never replace missing memory counters with file size.
- Run `python -m scripts.benchmarks.audit_timing` to list timed sources.

## Evidence and resources

- New runs go under `data/benchmarks/<YYYY-MM-DD>/`. Media areas nest under `media_inputs/`.
- Every run that records VRAM also records RAM, CPU and SSD usage in `artifacts/resources.json`. Raw samples stay under `logs/`.
- Retention keeps the newest five runs per case plus every cited run. Cited measurements back defaults and stay protected.
- Scratch probes that back no default land under `runs/temp/scratch` and prune after seven days.

### Runs

- Every long runner takes a smoke mode and prints a plan estimate before starting.
- A surprising result is investigated with a separating experiment. Retract an invalidated hypothesis explicitly.
