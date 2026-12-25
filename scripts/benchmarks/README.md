# Benchmarks

Benchmark runners and their timing support live here, separate from correctness and smoke tests in `scripts/tests`.

- Cross-engine LLM benchmark: [inference_engines/](inference_engines/README.md). Runs one coding corpus across engines and reports native prefill, decode and TTFT.
- [Comparison vectors](COMPARISON-VECTORS.md) own the dimensions a result may vary on: engine, build, backend, harness, model, quantization, vendor quantization, MoE offload and memory envelope.
- [Coding engine ranking](CODING-ENGINE-RANKING.md) ranks the engines per coding model from measured task times, with each build's date and commit.
- Coding agents: [coding_agent/](coding_agent/README.md) (`bat/windows/benchmarks/benchmark_coding_agent.bat`) and the external [Harness Leaderboard](https://huggingface.co/spaces/harness-hub/harness-leaderboard) comparing harnesses on the same model and weights by macro resolve rate and cost.
- Injected-defect repair: [bug_hunt/](bug_hunt/README.md). A disposable copy, one hidden check and no git.

## External model leaderboards

- Model capability: [Artificial Analysis open-weight LLMs](https://artificialanalysis.ai/leaderboards/models?weights=open) ranks open-weight models across intelligence and size, showing the gap between high, mid and low ranges.
- Local fit: [TelperionAI capabilities index](https://huggingface.co/spaces/TelperionAI/capabilities-index) maps capability against realistic local memory and hardware fit for finding mid-range and low-range models that match a PC spec.
- Harness comparison: [local Qwen4](https://huggingface.co/spaces/harness-hub/harness-leaderboard?model=qwen4-35b-a3b-fp8&effort=high&x=cost&y=terminal-bench-2.1&weight=50) and [nonlocal DeepSeek V4.1 Flash](https://huggingface.co/spaces/harness-hub/harness-leaderboard?model=deepseek-v4.1-flash&effort=high&x=cost&y=terminal-bench-2.1&weight=50) on the Harness Leaderboard filter one model at high effort, plotting cost against Terminal-Bench 2.1.

## Feature implementation

- Feature implementation: [feature_impl/](feature_impl/README.md). A feature removed, code-only or with its tests, graded by test counts and a hidden check. It shares the [exercise](exercise/sandbox.py) machinery with bug hunt.
- Measured tables: [model comparisons](MODEL-COMPARISONS.md). Area guides: [ASR](speech/asr/README.md), [KoboldCpp](koboldcpp/README.md), [language practice](language/README.md), [llama.cpp](llamacpp/README.md) and [shared timing support](shared/README.md).
- Language practice vs Lemonade (`bat/windows/benchmarks/benchmark_framework_compare.bat`): chat,
  speech and recognition on the language corpus, one stack at a time, with an extra arm for the
  practice recogniser's Whisper build.
- Every long run records [provenance](shared/provenance.py) so a later run can tell what changed.
- Long runners print a [PLAN] estimate from measured rates before starting and offer a mini mode at
  smoke settings, so cost and config errors surface in seconds.

## Resource records

Every benchmark or probe run that records VRAM also records full RAM, CPU and SSD usage in one
`artifacts/resources.json` document with `vram` and `host` sections. Raw samples stay under `logs/`,
and canonical measurement records carry a `resources` snapshot. `BenchmarkResources` and the shared
resource sampler own this.

## The llama.cpp build sweep

- The llama.cpp build sweep (`benchmark_llm_inference`) is retired and deleted.

New runs go under `data/benchmarks` , inside a `YYYY-MM-DD` folder for their date. Media-generation areas
(`sdcpp`, `comfyui` ) nest under `media_inputs/` . `asr` and `koboldcpp` stay at the root because the same
engines serve language practice. Existing evidence stays at its historical path.

- Measurement that backs a default is protected evidence, never temp.
- The run lands in its dated benchmark folder like any other run, and the owning note or config cites
  its run id.
- Retention keeps the newest five runs per case plus every cited run, so a cited default measurement
  survives pruning until the citation is removed.
- Uncited runs are ordinary history and prune normally.
- Scratch and probe output that backs no default is temp and lands under `runs/temp/scratch`,
  pruned after 7 days.

`shared/benchmark.py` covers timing across ASR, TTS, language models and images. Adapters own loading, request
protocols and task-owned cleanup. Runners that alternate arm order call
`scripts.shared.alternation.measured_order` , which rotates the starting arm each round. Fixed-order runners
stay fixed.


### The model inventory can

The [model inventory](../download/models/METADATA.md) can index existing reports
as measured metadata, separately from declared capabilities and published quality.
Record exact checkpoint, runtime/device/settings, corpus, execution context and
resource-counter scope. Never replace missing memory counters with file size.

1. Create `BenchmarkLifecycle` with an identity tied to the actual process and loaded model.
2. `prepare(startup, load)` records separate phases when observable. Use `combined=True`
   when startup and loading cannot be separated. `adopt_prepared` imports a measured
   setup interval from an existing runner. Never estimate or subtract loading costs.
- Run `warmup`. For lazy loading use `includes_model_load=True`. That phase is explicitly loading plus first inference, never pure loading. Treat warmup as the probe: shared server and CLI arm runners abort before measured repetitions when warmup blows its budget. A settings pathology such as missing flash attention shows there first and costs minutes, not a full run.
4. Wrap requests with `measure` or `request`. Keep input preparation and artifact
   writing outside the timed callback where possible. Record the boundary when an
   adapter includes serialization, decoding or saving.
5. Record first output with `timing.mark("first_output")` for streaming. Total request
   duration alone does not measure interactive streaming latency.

## Preserve record() including failures

6. Preserve `record()` including failures. Clean up owned processes in `finally`
   or with the lifecycle context manager. Process ownership: [AGENTS](../../.agents/AGENTS.md).

Only completed `resident_request` rows qualify for `summarize_requests`.
Warmup, startup, model loading, cleanup, failed requests and old wall-time samples
are excluded. The summary reports median, minimum, maximum and range. p95 requires 20 samples.
Retain native decode/kernel metrics as separate fields. HTTP request time is not decode throughput.

A surprising number is investigated, not excused as a configuration artifact: rerun the
configuration where the claim should hold, then state whether the component genuinely
lacks the capability. A root-cause claim needs an experiment that separates the
hypotheses, and an invalidated hypothesis is retracted explicitly.

`resident_http.py` provides a task-owned persistent HTTP process for any domain.
It refuses occupied ports. A model reload within the same PID must change the
adapter identity. The lifecycle cannot discover hidden server-side reloads.

`fork()` gives concurrent API requests independent recorders tied to the verified
warmed session. Identity checks run outside request timing. `accept=` rejects
backend error responses without ranking them as successful requests.
`measure_cold_process` records only a process total. Unobservable startup/loading/
inference fields remain null. It never qualifies as resident speed.
`workflow_timing` similarly records pipeline totals when runtime offloading/loading
cannot be isolated, rather than claiming resident inference.

Run `python -m scripts.benchmarks.audit_timing` to review timed sources. Model-free correctness and functional
smoke tests stay in `scripts/tests` . They do not belong to performance rankings. Historical evidence is
immutable. Cold CLI probes remain useful compatibility checks, but cannot establish resident speed rankings.
