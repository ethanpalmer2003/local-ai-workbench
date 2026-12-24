# Native llama.cpp benchmarks

- `benchmark_speedbench`: fresh generation / speculation `benchmark_ngram`: matched local copy/generation cases `benchmark_repetition`: repetition-loop screen across sampler settings.
- `benchmark_context_stream`: context occupancy/cache behavior `benchmark_llamacpp_profiles`: build/profile screen.
- `benchmark_backends`: paired HRX and ROCm Lemonade screen, parked with HRX work.
- Downloaded tools: `frameworks/benchmarks/{speed-bench,club-rdna16}`. Project runners and English/code scope remain owned here.
- Native checks are live work. Match request/settings/order. Warm up. Record exact model/template/hash/reasoning and sampled resource baselines.

## Shared benchmark reasoning is

- Shared benchmark reasoning is low. Normal launcher default is medium. Historical mixed/template-default reasoning cannot rank medium performance.
- Run from `<repo>` with the project interpreter. Use each module's CLI for bounded subsets. Package/source updates are separate.
- Backend sessions reuse only compatible healthy servers and preserve unrelated sessions. Occupied ports are refused unless the test explicitly covers them.
- Reports include timing, token/output correctness, failure/cleanup and memory evidence where available. New results remain under `data/benchmarks/llamacpp/`.
- [Model/profile screen](../MODEL-COMPARISONS.md), [settings and measured choices](../../config/llamacpp/TUNING.md), [benchmark rules](../README.md).

## Medium/high-context grids and repeated

- Medium/high-context grids and repeated Vulkan variation investigations remain deferred in [TODO](../../../notes/TODO.md).
