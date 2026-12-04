# TODO

- Work that will happen: the decision is made and the owner is linked; open choices live in [OPEN-QUESTIONS](OPEN-QUESTIONS.md).
- Entries do not authorize live tests, package changes or long runs. Upstream defects stay in [UPSTREAM](UPSTREAM-INDEX.md), evidence in [STATUS](../scripts/tests/notes/STATUS-INDEX.md).
- Each entry ends with a rough duration.

## Broken now
Work that failed when last tried; the recorded state, not re-tested today. A diagnosis or fix comes before new comparisons.

- [ ] Make the latest HRX stack see the GPU: `llama-server` builds against `hrx-system` `b6ad3f37e` with the registered API-port patch, but the staged `hrx-info` reports `amdgpu: 0 devices` with the new and the installed `hsa-runtime64.dll`, so ROCr/HAL device enumeration is the next fault. Also restore `scripts/benchmarks/llamacpp/hrx/hrx_tensor_probe.cpp`, which is missing from the repository and currently replaced by the installed probe binary. The three registered fixes drift against the 2026-12-03 head, so build upstream alone first and keep `--with-fixes` for a later patched attempt. [HRX limits](../scripts/config/llamacpp/HRX.md). ~3 h

- [ ] Take the Loom device failure upstream once it is confirmed, then retry the comparison: it reproduces on the installed 0.3.0 release, re-run 2026-12-03 by the broken retest (`runs/benchmarks/inference_engines/retest/broken/2026-12-03/1796334850427803700`) - `loom-serve --device=amdgpu`, `rdna`, `rdna://1` and `amdgpu://1` all exit 1 with `NOT_FOUND; no AMD endpoint matches the selected family and path` (`runtime/src/iree/hal/driver/amd/driver.c:843`) whatever `HIP_VISIBLE_DEVICES` or `ROCR_VISIBLE_DEVICES` say, while `amdf-info --device=rdna --activate` reports `Activation: OK` on `rdna://0`, the integrated adapter, and `--device=rdna://1 --activate` does the same on the RX 7800 XT (`gfx1102`, 15.8 GiB) even though `loom-run --list_devices=amdgpu` lists no device and `--list_devices=vulkan` lists two; `--format=json` lists the RX 7800 XT as `gfx1102`, ordinal 1. `--device=task` starts and registers `Qwen/Qwen2.5-0.5B-Instruct`, but a chat request was still 503 after four minutes. Next: let the CPU path finish to prove the package and the server, then try an explicit device document, and only then write the upstream question; the console scripts need `PYTHONPATH` pointing at `frameworks/loom/sdk`, since their shims load the `loom` package from beside them, and `loom-fetch` writes its hub cache into `data/huggingface/models` unless `--cache` names `data/huggingface/hub`, which the layout check reads as an unregistered model root. The symptom is recorded in [upstream](../notes/UPSTREAM-INDEX.md). Baseline for the same GGUF on llama.cpp Vulkan 1.0.0-dev (12422, a681a53b6): 472 tok/s median over five 128-token runs. ~2 h

- [ ] Validate Handy microphone selection, dictation and paste. `selected_microphone` is null and the last attempt captured 0 samples in 17 ms, so the device is the suspect; model, VAD and hotkey are configured. ~30-45 min

- [ ] Finish live voice-practice checks on both chat consumers: pipelining, capture, playback and echo. Saved-PCM path passes; the browser mic returns audio requests but no transcript. [Scenario matrix](../scripts/launchers/asr/MULTIUSE-SCENARIOS.md). ~45-60 min

- [ ] Measure multilingual/noisy accuracy and microphone latency: capture produced no transcript, and only the English clips have been scored although the pinned corpus carries twenty each of English, Spanish, French and Japanese. [Evaluation](asr/ASR-EVALUATION.md), [coverage inventory](../scripts/benchmarks/asr/coverage.py). ~45-60 min

- [ ] Explain why generation stops after a few tokens at a 96K prompt: reasoning on returns only `<think>`,
  reasoning off a 17-token fragment, both far under a 256-token budget, while 32K, 40K and 64K answer fully.
  Probe once with a plain long-generation prompt at 96K: if that also stops early the deep allocation is the
  cause, and if it runs the fault is in the rewrite prompt or the grading path. [Result](../scripts/tests/notes/OUTCOMES.md).
  ~30 min

## Needs research
Questions that need a comparison or a reading pass before any code is written.

- [ ] Choose a documentation retrieval approach before building one: compare existing implementations and contextual-RAG variants (chunk-context augmentation, hybrid BM25 plus vectors, reranking) instead of hand-writing a chunker. [Anthropic contextual retrieval](https://www.anthropic.com/research/contextual-retrieval) is the reference design. The only embeddings available are the local server (`scripts/launchers/embeddings.py`, `embeddinggemma-2`): the OpenCode Go endpoint rejects outside clients (`x-opencode-session` required) and Zen is pay-as-you-go with no balance. [similarity](../scripts/review/SIMILARITY.md). ~1 h to compare, ~2-4 h to build

- [ ] Decide whether GAIA's gaiacpp belongs in the harness set: gaiacpp is AMD's native C++ agent in GAIA 0.27 (beta), not an inference engine, and it calls Lemonade Server for the model. Options: leave it untracked; add it to `update_frameworks` as a candidate harness that needs a Lemonade endpoint; or install GAIA and screen it against Pi on one coding task. [Lemonade launcher](../scripts/launchers/lemonade_server.py), [LLM engines](../scripts/benchmarks/inference_engines/LLM-ENGINES.md). ~1 h

## Testing (needs model runs)
Capability or quality checks that need the model stack; not failures.

- [ ] Judge the Q2_K and Q4_K_M encoder pair on quality: both 5 s clips were saved with effectively equal timing and peak, so watch the two and record which keeps. [Screen](reviews/COMFYUI-VIDEO-2026-11-09.md). ~15 min

## Unattended
Code work that runs here without a live model.

- [ ] Grow the speech workspace into the one screen that manages every default stack: [speech.html](../scripts/tests/ui/speech.html) with [launcher_speech.py](../scripts/launchers/launcher_speech.py) already drives the LLM, ASR and AudioCpp TTS arms with residency toggles, settings and a comparison tab, while image generation still starts through the ComfyUI and sd.cpp launchers with no shared screen. Add those arms in the same shape (load and unload, model pick, the same settings keys, a generated-image panel where the audio player sits), keep one settings contract across all of them, and cover the new controls with the front-end wiring check plus a comparison case beside [audiocpp_comparison.cjs](../scripts/tests/cases/audiocpp/audiocpp_comparison.cjs). ~4-6 h

## Nice to have, deferred
Quality comparisons and swaps that wait on time, a release or an install. Not failures.

- [ ] Scrub private model names from published history: the current tree is clean, but the private audit's `--history` reports 22 older blobs; a rewrite force-pushes every branch, so it needs explicit approval. Use `python data/input/tools/scrub.py rewrite` and `verify` once approved. ~30 min

- [ ] Judge Inkling 2 Mini on harder tasks against the 27B. On 2026-11-23 at 32K, Pi, one repeat, all three local coding tasks passed on both builds: mainline `vulkan` b12651 (f5e6915c2) ran the `Mainline_Support` copy at 32.1, 26.5 and 30.3 s (median 30.3) with 43.0 tok/s decode and 607 prefill, while `unsloth` b12649-mix c7059d6 ran the root copy with DSpark at 28.3, 55.7 and 40.8 s (median 40.8) with 54.1 decode at 80% acceptance and 195 prefill; the 27B's two-task median is 35.2. Hard-task quality is still unmeasured, and mainline still rejects the DSpark drafter on a vocab mismatch. [Ranking](../scripts/benchmarks/CODING-ENGINE-RANKING.md). ~1 h


- [ ] Screen Strata against 27B on harder coding/output-format tasks; verify turn-budget cleanup. A paired 64K run on the rolling vulkan build b12602 with Pi, one repeat each, passed both tasks on both arms: Strata median 60.4 s against the 27B's 43.6 s (`whitespace` 58.2 against 19.8, `ledger` 62.6 against 67.5), at 162/30.0 tok/s prefill/decode against 468/55.2, and 33,978 total tokens against 23,782. Strata lost the short task and won the two-file one; harder tasks and turn-budget cleanup stay unmeasured. The app has since moved to 0.2.18 with control and engine 0.1.64, so rerun the pair on that bundle rather than comparing against the 0.1.60 row. [Results](../scripts/tests/notes/OUTCOMES.md). ~1 h

- [ ] Compare Qwen4-35B-A3B (Unsloth UD) on llama.cpp and Strata once Strata supports it: llama.cpp is done on 2026-12-03 with UD-IQ3_XXS (28.7 GB) at the shared 32K quick size, `--load-mode mmap --lazy-mode on -ot per_layer_token_embd=CPU` and `--no-jinja`: 44.3 tok/s decode, 976 cold prefill, TTFT 0.086 s, with the 10.99 GB token embedding mapped from SSD and 15.7 GB of layers on Vulkan ([comparison](../scripts/benchmarks/MODEL-COMPARISONS.md)). Strata still needs an engine family for Qwen4 before its arm exists. UD-IQ2_XXS at 23.4 GB remains the smaller alternative if RAM pressure wins. ~2 h
- [ ] Add Inkling 2 Mini to Strata through the model file that already exists, then retire the Qwen3.8 Flash Next pack. Strata's terminal accepts it in place and a 2026-12-03 run served it at 16K with 15.5 of 16.0 GiB in use, decoding 24.4 tok/s against llama.cpp's 50.0 at 32K ([comparison](../scripts/benchmarks/MODEL-COMPARISONS.md)). What remains is a repo launcher config beside `decode.json`/`prefill.json`, then the Flash Next pack can be deleted. ~1 h
- [ ] Add a comparison row for RustingStrata and LexiEngine. Neither is installed: RustingStrata needs a Vulkan 1.3 driver with subgroup 32 (or fixed 64), device-coherent memory for CPU-resident experts, and tunable `STRATA_VK_*` switches; LexiEngine ships as a USB image or a Linux/WSL install, so Windows means WSL2 with GPU passthrough. Both speak an OpenAI-compatible API, so the `--engine endpoint` arm of `benchmark_coding_engines` is the one to point at them; their caveats are in [the engine notes](../scripts/benchmarks/inference_engines/README.md). ~2 h

- [ ] Swap the two large coding models from static IQ quants to Unsloth dynamic ones once their Qwen4 builds exist: Flash Next behind the Strata profiles ([decode](../scripts/config/strata/decode.json), [prefill](../scripts/config/strata/prefill.json)) is IQ2_XS and the 27B coding model is IQ3_XXS ([catalog](../scripts/config/models/catalog.json)), so the swap is one comparison per model at the same bit budget, quality first and decode second. ~2 h
