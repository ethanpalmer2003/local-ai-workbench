# Coding-agent benchmarks

- Runner: `scripts.benchmarks.coding_agent.shared.benchmark_agents`. Regression tests remain in `scripts/tests/cases/coding_agent/`.
- Results: `scripts.benchmarks.coding_agent.shared.agent_results` covers the `Result` record and writes `results.json`, `summary.json`, `results.csv` and `comparison.md` while a run is still going.
- Shared runners compare models on identical English/code tasks, with Pi as the only client.
  LittleCoder, Oh My Pi and NanoCoder stay wired but are disabled. So `--clients` offers `pi` alone,
  and a benchmark run cannot select them.

```text
<repo>/bat/windows/benchmarks/benchmark_coding_agent.bat
<repo>/bat/windows/benchmarks/benchmark_coding_agent.bat --backends llamacpp strata
```

- Benchmark defaults: low reasoning. Normal launchers use medium. Use the same prompt, model/profile, context, token/turn budget, client extension mode and task checkout.
- Each result records task seconds plus server-reported token totals, cached tokens, median TTFT, tokens prefilled, prefill tok/s, decode tok/s and draft acceptance. Raw per-request records, including every native `timings` block, stay in `logs/<backend>/<client>/<task>/<repeat>/requests.json` `artifacts/comparison.md` carries the medians.
- Separate client correctness from speed. One task/repetition does not rank clients/models generally. Client-injected instructions and different token totals are confounders.
- Strata/llama.cpp comparisons require matched native settings and recorded context/cache behavior. [Model/profile guide](../MODEL-COMPARISONS.md).
- Benchmark and update runs own the host: chosen ports are freed first, never reused or refused. Collect baseline/stage/process memory and owned-child cleanup.

## Source tasks and test

- Source tasks and test contracts stay versioned. Downloaded Aider Polyglot/other upstream tools remain in `frameworks/benchmarks`.
- Results: new `data/benchmarks/coding_agent/shared/benchmark_agents/`. Historical `benchmark_frameworks/` and `runs/tests/harnesses/` were superseded and retired to trash.
- Read compact summaries while waiting. Preserve incomplete evidence. [Estimates](../../tests/notes/ESTIMATES.md), [test rules](../../tests/README.md).
- Additional grids/technical-Markdown workloads remain in the [TODO](../../../notes/TODO.md). No automatic resumption.
- External reference: the [Harness Leaderboard](https://huggingface.co/spaces/harness-hub/harness-leaderboard) compares coding-agent harnesses, including Goose and Oppi, on the same model and weights. Its headline score is macro resolve rate across Terminal-Bench 2.1 and DeepSWE v1.1 through Harbor, shown beside cost. Model-filtered views cover the [local Qwen4 default](https://huggingface.co/spaces/harness-hub/harness-leaderboard?model=qwen4-35b-a3b-fp8&effort=high&x=cost&y=terminal-bench-2.1&weight=50) and the [nonlocal DeepSeek V4.1 Flash default](https://huggingface.co/spaces/harness-hub/harness-leaderboard?model=deepseek-v4.1-flash&effort=high&x=cost&y=terminal-bench-2.1&weight=50) at high effort.
