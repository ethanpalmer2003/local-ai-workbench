# TODO

- Work that will happen: the decision is made and the owner is linked. Open choices live in [OPEN-QUESTIONS](OPEN-QUESTIONS.md).
- Entries do not authorize live tests, package changes or long runs. Upstream defects stay in [UPSTREAM](UPSTREAM-INDEX.md), evidence in [STATUS](../scripts/tests/notes/STATUS-INDEX.md).
- Each entry ends with a rough duration.

## Broken now
Work that failed when last tried. The recorded state, not re-tested today. A diagnosis or fix comes before new comparisons.

- [ ] Make the latest HRX stack see the GPU: `llama-server` builds against `hrx-system` `b6ad3f37e` with the registered API-port patch, but the staged `hrx-info` reports `amdgpu: 0 devices` with the new and the installed `hsa-runtime64.dll`, so ROCr/HAL device enumeration is the next fault. Also restore `scripts/benchmarks/llamacpp/hrx/hrx_tensor_probe.cpp`, which is missing from the repository and currently replaced by the installed probe binary. The three registered fixes drift against the 2026-12-03 head, so build upstream alone first and keep `--with-fixes` for a later patched attempt. [HRX limits](../scripts/config/llamacpp/HRX.md). ~3 h

- [ ] Take the Loom device failure upstream once it is confirmed, then retry the comparison: it reproduces on the installed 0.3.0 release, re-run 2026-12-03 by the broken retest (`runs/benchmarks/inference_engines/retest/broken/2026-12-03/1796334850427803700`) - `loom-serve --device=amdgpu`, `rdna`, `rdna://1` and `amdgpu://1` all exit 1 with `NOT_FOUND; no AMD endpoint matches the selected family and path` (`runtime/src/iree/hal/driver/amd/driver.c:843`) whatever `HIP_VISIBLE_DEVICES` or `ROCR_VISIBLE_DEVICES` say, while `amdf-info --device=rdna --activate` reports `Activation: OK` on `rdna://0`, the integrated adapter, and `--device=rdna://1 --activate` does the same on the RX 7800 XT (`gfx1102`, 15.8 GiB) even though `loom-run --list_devices=amdgpu` lists no device and `--list_devices=vulkan` lists two `--format=json` lists the RX 7800 XT as `gfx1102`, ordinal 1. `--device=task` starts and registers `Qwen/Qwen2.5-0.5B-Instruct`, but a chat request was still 503 after four minutes. Next: let the CPU path finish to prove the package and the server, then try an explicit device document, and only then write the upstream question. The console scripts need `PYTHONPATH` pointing at `frameworks/loom/sdk`, since their shims load the `loom` package from beside them, and `loom-fetch` writes its hub cache into `data/huggingface/models` unless `--cache` names `data/huggingface/hub`, which the layout check reads as an unregistered model root. The symptom is recorded in [upstream](../notes/UPSTREAM-INDEX.md). Baseline for the same GGUF on llama.cpp Vulkan 1.0.0-dev (12422, a681a53b6): 472 tok/s median over five 128-token runs. ~2 h

- [ ] Validate Handy microphone selection, dictation and paste. `selected_microphone` is null and the last attempt captured 0 samples in 17 ms, so the device is the suspect. Model, VAD and hotkey are configured. ~30-45 min

- [ ] Finish live voice-practice checks on both chat consumers: pipelining, capture, playback and echo. Saved-PCM path passes. The browser mic returns audio requests but no transcript. [Scenario matrix](../scripts/launchers/asr/MULTIUSE-SCENARIOS.md). ~45-60 min

- [ ] Measure multilingual/noisy accuracy and microphone latency: capture produced no transcript, and only the English clips have been scored although the pinned corpus carries twenty each of English, Spanish, French and Japanese. [Evaluation](asr/ASR-EVALUATION.md), [coverage inventory](../scripts/benchmarks/asr/coverage.py). ~45-60 min

- [ ] Explain why generation stops after a few tokens at a 96K prompt: reasoning on returns only `<think>`,
  reasoning off a 17-token fragment, both far under a 256-token budget, while 32K, 40K and 64K answer fully.
  Probe once with a plain long-generation prompt at 96K: if that also stops early the deep allocation is the
  cause, and if it runs the fault is in the rewrite prompt or the grading path. [Result](../scripts/tests/notes/OUTCOMES.md).
  ~30 min

## Needs research
Questions that need a comparison or a reading pass before any code is written.

- [ ] Choose a documentation retrieval approach before building one: compare existing implementations and contextual-RAG variants (chunk-context augmentation, hybrid BM25 plus vectors, reranking) instead of hand-writing a chunker. [Anthropic contextual retrieval](https://www.anthropic.com/research/contextual-retrieval) is the reference design. The only embeddings available are the local server (`scripts/launchers/embeddings.py`, `embeddinggemma-2`): the OpenCode Go endpoint rejects outside clients (`x-opencode-session` required) and Zen is pay-as-you-go with no balance. [similarity](../scripts/review/SIMILARITY.md). ~1 h to compare, ~2-4 h to build

- [ ] Decide whether GAIA's gaiacpp belongs in the harness set: gaiacpp is AMD's native C++ agent in GAIA 0.27 (beta), not an inference engine, and it calls Lemonade Server for the model. Options: leave it untracked. Add it to `update_frameworks` as a candidate harness that needs a Lemonade endpoint. Or install GAIA and screen it against Pi on one coding task. [Lemonade launcher](../scripts/launchers/lemonade_server.py), [LLM engines](../scripts/benchmarks/inference_engines/LLM-ENGINES.md). ~1 h

## Testing (needs model runs)
Capability or quality checks that need the model stack. Not failures.

- [ ] Judge the Q2_K and Q4_K_M encoder pair on quality: both 5 s clips were saved with effectively equal timing and peak, so watch the two and record which keeps. [Screen](reviews/COMFYUI-VIDEO-2026-11-09.md). ~15 min

- [ ] Measure the combined `draft-mtp,ngram-mod` drafter now enabled on `qwen4` on ngram-heavy code and at 64K: the 32K fresh-prose pair picked llama.cpp (45.4 against Strata's 40.7 warm decode), but ngram made no drafts there and the 64K arms are unmeasured. [Model memory](../scripts/config/notes/MODEL-MEMORY.md), [coding agents](../scripts/benchmarks/coding_agents/README.md). ~30 min

## Unattended
Code work that runs here without a live model.

- [ ] Grow the speech workspace into the one screen that manages every default stack: [speech.html](../scripts/tests/ui/speech.html) with [launcher_speech.py](../scripts/launchers/launcher_speech.py) already drives the LLM, ASR and AudioCpp TTS arms with residency toggles, settings and a comparison tab, while image generation still starts through the ComfyUI and sd.cpp launchers with no shared screen. Add those arms in the same shape (load and unload, model pick, the same settings keys, a generated-image panel where the audio player sits), keep one settings contract across all of them, and cover the new controls with the front-end wiring check plus a comparison case beside [audiocpp_comparison.cjs](../scripts/tests/cases/audiocpp/audiocpp_comparison.cjs). ~4-6 h

- [ ] Give the test selector an explicit broadness mode instead of inferring it from the caller: `full` (every class), `unpushed` (working tree plus commits the upstream lacks), `uncommitted` (working tree, index and untracked paths against `HEAD`) and `staged` (index against `HEAD`). The hooks keep their flags and map `--push` to `full` after its no-code check and `--commit` to `staged`, while a manual run can pick any level instead of only defaulting to `unpushed`. Each mode picks its prose base too: `HEAD` against the index for `staged`, `HEAD` against disk for `uncommitted`, upstream against disk for `unpushed`. Settle the mode names and whether `uncommitted` earns its own level. [Checks](../.agents/CHECKS.md), [selector](../scripts/tests/scoped_selection.py), [runner](../scripts/tests/run.py). ~1-2 h

- [ ] Review the four `__init__.py` files that carry code, then empty them so every init is docstring-only: `scripts/config/models/__init__.py` re-exports 11 names for 19 importers, `scripts/review/__init__.py` holds `MAX_REPORTED`, `scripts/benchmarks/shared/__init__.py` holds `BENCHMARK_SECONDS`, and `scripts/download/models/__init__.py` holds `DOWNLOAD_SECONDS`. Decide per file whether the name belongs at package level or in a named module, move it, rewrite the importers, and keep the file as a package marker so [the import graph](../scripts/shared/import_graph.py) still adds the parent-package edges. Decide whether the models package needs a public re-export module or direct catalog imports. Add a deterministic review check that parses every `__init__.py` and fails on any node after its module docstring, with a test and the usual section registration, so the convention cannot drift. ~2-3 h

- [ ] Separate the prose filter's two questions: the predicate returns True for every non-Python path, so `code_changes` holds paths that were never judged and exit 4 ("no code change") fires only for a pure-Python prose set. Decide whether to rename the list, filter to `.py` before that exit, or return a tri-state, and keep the live `.bat` route to `test_bat_launchers` working. The module check stays the owner of "names a module". [Selector](../scripts/tests/scoped_selection.py), [prose filter](../scripts/shared/code_changes.py). ~1 h

## Nice to have, deferred
Quality comparisons and swaps that wait on time, a release or an install. Not failures.

- [ ] Judge Inkling 2 Mini on harder tasks against the 27B. On 2026-11-23 at 32K, Pi, one repeat, all three local coding tasks passed on both builds: mainline `vulkan` b12651 (f5e6915c2) ran the `Mainline_Support` copy at 32.1, 26.5 and 30.3 s (median 30.3) with 43.0 tok/s decode and 607 prefill, while `unsloth` b12649-mix c7059d6 ran the root copy with DSpark at 28.3, 55.7 and 40.8 s (median 40.8) with 54.1 decode at 80% acceptance and 195 prefill. The 27B's two-task median is 35.2. Hard-task quality is still unmeasured, and mainline still rejects the DSpark drafter on a vocab mismatch. [Ranking](../scripts/benchmarks/CODING-ENGINE-RANKING.md). ~1 h


- [ ] Screen Strata against 27B on harder coding/output-format tasks. Verify turn-budget cleanup. A paired 64K run on the rolling vulkan build b12602 with Pi, one repeat each, passed both tasks on both arms: Strata median 60.4 s against the 27B's 43.6 s (`whitespace` 58.2 against 19.8, `ledger` 62.6 against 67.5), at 162/30.0 tok/s prefill/decode against 468/55.2, and 33,978 total tokens against 23,782. Strata lost the short task and won the two-file one. Harder tasks and turn-budget cleanup stay unmeasured. The app has since moved to 0.2.18 with control and engine 0.1.64, so rerun the pair on that bundle rather than comparing against the 0.1.60 row. [Results](../scripts/tests/notes/OUTCOMES.md). ~1 h

- [ ] Decide whether to download Strata's supported Qwen4 variant, then compare it with llama.cpp. llama.cpp is done on 2026-12-03 with UD-IQ3_XXS (28.7 GB) at 32K, `--load-mode mmap --lazy-mode on -ot per_layer_token_embd=CPU` and `--no-jinja`: 44.3 tok/s decode, 976 cold prefill, TTFT 0.086 s ([comparison](../scripts/benchmarks/MODEL-COMPARISONS.md)). Strata control 0.1.74 recognizes Qwen4 only as Unsloth **UD-Q4_K_XL** (38 GB, plus a draft layer and picture reader) or a `.strata` build `models import --plan` rejects our IQ3_XXS as `unrecognized_or_unsupported_model_variant`, and the `strata-q4-lite` shape engine is not installed. Downloading the supported GGUF is about 40 GB. Without that download, keep Qwen4 on llama.cpp. ~2 h plus the download
- [ ] Measure Inkling 2 Mini on Strata at 32K over long coding tasks: the 2026-12-04 load-and-answer probe only established that the 32K profile starts and replies. Cold prefill, sustained decode and VRAM headroom are unmeasured. [Profile](../scripts/config/strata/inkling.json), [tuning](../scripts/config/strata/TUNING.md). ~1 h
- [ ] Add a comparison row for RustingStrata and LexiEngine. Neither is installed: RustingStrata needs a Vulkan 1.3 driver with subgroup 32 (or fixed 64), device-coherent memory for CPU-resident experts, and tunable `STRATA_VK_*` switches. LexiEngine ships as a USB image or a Linux/WSL install, so Windows means WSL2 with GPU passthrough. Both speak an OpenAI-compatible API, so the `--engine endpoint` arm of `benchmark_coding_engines` is the one to point at them. Their caveats are in [the engine notes](../scripts/benchmarks/inference_engines/README.md). ~2 h

- [ ] Swap the two large coding models from static IQ quants to Unsloth dynamic ones once their Qwen4 builds exist: the 27B coding model is IQ3_XXS ([catalog](../scripts/config/models/catalog.json)). The retired Strata Flash Next profile no longer participates. ~2 h
