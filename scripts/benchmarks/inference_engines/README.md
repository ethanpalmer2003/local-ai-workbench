# Strata vs Avalon inference benchmark

- Runner: `scripts.benchmarks.inference_engines.benchmark_strata_avalon`. Entry `<repo>/bat/windows/benchmarks/benchmark_strata_avalon.bat`.
- Answers "which engine is faster, and in which phase". The [coding-agent benchmark](../coding_agent/README.md) answers "does the agent finish the task".
- Generic cross-engine runner: `scripts.benchmarks.inference_engines.benchmark_coding_engines` runs one coding corpus (two tasks, one fresh generation and one rewrite of given code) with cold and warm requests against `--engine llamacpp` (a configured profile/build) or `--engine endpoint` (any OpenAI-compatible server, including Strata, Avalon, Lemonade and KoboldCpp). It reports cold prefill, warm prefill, decode, TTFT and draft acceptance from each server's own timings, which makes it the comparable row across engines.

```powershell
<repo>/bat/windows/benchmarks/benchmark_strata_avalon.bat
<repo>/bat/windows/benchmarks/benchmark_strata_avalon.bat --engines strata --repeats 5
<repo>/bat/windows/benchmarks/benchmark_strata_avalon.bat --conversation --strata-resident-experts
python -m scripts.benchmarks.inference_engines.benchmark_coding_engines --engine llamacpp --profile inkling
```

Both arms serve the same Strata Swift IQ2_XS weights with the `strata_profiles` contract (long Python prefix, 128 tokens, temperature 0, seed 42), so their medians share one scope. The first sample per arm is discarded (`--warmup-samples`) because it pays the cold expert pages. Arms run sequentially. Whatever holds a chosen port is stopped first, so a run never waits on a session. `--draft-n-max` sets Avalon's MTP depth `--strata-resident-experts` and `--strata-cache-floor-mib` alter the Strata arm only.

## Engines here

Membership, status and evidence for every engine: [the roster](GENERATED-LLM-ENGINES.md). Retest procedure
and per-engine owners: [LLM engines](LLM-ENGINES.md).

## Loom probe

`python -m scripts.benchmarks.inference_engines.loom_probe --device <uri>` starts `loom-serve` with the cached 0.5B card, waits for its ready event, then reads `/v1/status`. A failed registration returns at once with the compiler error it carries, so a broken port costs a second rather than a timeout. The broken retest uses it, and a Loom pass means a model registered, not just a server that stayed up.

## Engines to try

Queued, neither installed: [trial engines](TRIAL-ENGINES.md).

## Feature parity, and why Avalon prefills slower

| Feature | Strata arm | Avalon arm | Blocking evidence |
| --- | --- | --- | --- |
| MTP speculation | on (`--spec 4`) | on (`--spec-type draft-mtp`, `--spec-draft-n-max 2`, `-md avalon/mtp/mtp-...gguf`) | Avalon's head is a separate 1.4 GiB NextN GGUF, not the 89 GiB pack. Strata's `mtp-q2_0.gguf` is `qwen4exp-mtp`, which Avalon rejects. |
| Expert cache | on (`--expert-cache auto`) | on (`--moe-cache auto`, `GGML_CUDA_MOE_CACHE_MIN_EXPERT_KB=1`) | the 1 MiB floor skips these ~512 KiB experts and the fork aborts (`MUL_MAT_ID with host weights outside a hosted MoE block`) instead of falling back to the CPU. |
| Expert residency | `--mmap-experts`, the A/B arm | VRAM pool + RAM experts | The arena's rate "depends on the OS page cache holding 34 GB". 31 GiB RAM never fits it, so each prompt re-reads ~47 GB from SSD. `--resident-cpu-experts` keeps those experts in RAM instead. |
| Heat ranking | app-managed | none | `moe-cache-ranking.bin` ships only with Avalon's pack. |
| KV cache | `int8` | `q8_0`/`q8_0` | matched. |
| Prompt cache | on, parking refused | `--cache-ram 1024`, else off | Strata logged `0 reused + 3025 read` every sample: the 271 MiB snapshot plus the 2560 MiB floor exceeded the ~264 MiB free. Avalon defaults `--cache-ram` to 0 when the model exceeds RAM. |

## Measured

Dated per-build numbers live in run artifacts under `data/benchmarks/llm/` and in the [roster](GENERATED-LLM-ENGINES.md) evidence fields. Re-run the paired screen instead of quoting a stale row.

## Metric scope

Both arms report native server `timings`: prefill tok/s, decode tok/s and TTFT, plus parsed prompt-cache reuse per arm. HTTP request time is not decode throughput, and this is a paired screen, not a ranking. Every run records startup, warmup, samples, settings, failures and logs under `data/benchmarks/llm/`.

The retired llama.cpp build sweep was deleted with its sources.
