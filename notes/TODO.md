# TODO

- Work that will happen: the decision is made and the owner is linked. Open choices live in [OPEN-QUESTIONS](OPEN-QUESTIONS.md).
- Entries do not authorize live tests, package changes or long runs. Upstream defects stay in [UPSTREAM](UPSTREAM-INDEX.md), evidence in [STATUS](../scripts/tests/notes/STATUS-INDEX.md).
- Each entry ends with a rough duration.
- Entries stay short: the decision or next step, one owner link, and a duration. Symptom and evidence detail live in that owner, not here.

## Broken now
Work that failed when last tried. The recorded state, not re-tested today. A diagnosis or fix comes before new comparisons.

- [ ] Make the latest HRX stack see the GPU: `hrx-info` reports `amdgpu: 0 devices` with either ROCr DLL while HIP lists the RX 7800 XT, so ROCr/HAL enumeration is the next fault. Restore the missing `scripts/benchmarks/llamacpp/hrx/hrx_tensor_probe.cpp`, build upstream alone first, and keep `--with-fixes` for a later patched attempt. [HRX limits](../scripts/config/llamacpp/HRX.md), [upstream](UPSTREAM-INDEX.md). ~3 h

- [ ] Take the Loom device failure upstream once confirmed, then retry the comparison: reproduce with `loom_probe`, finish the CPU `task` path first to prove package and server, then try an explicit device document. Symptom and recorded evidence: [upstream](UPSTREAM-INDEX.md). ~2 h

- [ ] Validate Handy microphone selection, dictation and paste. `selected_microphone` is null and the last attempt captured 0 samples in 17 ms, so the device is the suspect. Model, VAD and hotkey are configured. ~30-45 min

- [ ] Finish live voice-practice checks on both chat consumers: pipelining, capture, playback and echo. Saved-PCM path passes. The browser mic returns audio requests but no transcript. [Scenario matrix](../scripts/launchers/asr/MULTIUSE-SCENARIOS.md). ~45-60 min

- [ ] Measure multilingual/noisy accuracy and microphone latency: capture produced no transcript, and only the English clips have been scored although the pinned corpus carries twenty each of English, Spanish, French and Japanese. [Evaluation](asr/ASR-EVALUATION.md), [coverage inventory](../scripts/benchmarks/asr/coverage.py). ~45-60 min

## Needs research
Questions that need a comparison or a reading pass before any code is written.

- [ ] Decide whether GAIA's gaiacpp belongs in the harness set: gaiacpp is AMD's native C++ agent in GAIA 0.27 (beta), not an inference engine, and it calls Lemonade Server for the model. Screened 2026-12-09 against Pi on the same Lemonade-served 12B model and task: both failed the hidden check. Gaiacpp made zero tool calls even with `--native-tools always`. Pi attempted an edit with hallucinated content and changed nothing. Lemonade loads the 12B only with `ctx_size` on the load request. See [upstream](UPSTREAM-INDEX.md) for the Qwen4 load failure. [Lemonade launcher](../scripts/launchers/lemonade_server.py), [LLM engines](../scripts/benchmarks/inference_engines/LLM-ENGINES.md). ~1 h

- [ ] Try hipfire (inference engine): a HIP/Rust engine built for AMD cards, but v0.4.8 does not link on native Windows and no model in the local set has an artifact, Gemma 4 E4B included. Recheck when a release publishes one. [Engines](../scripts/benchmarks/inference_engines/LLM-ENGINES.md). ~30 min to recheck

- [ ] Evaluate a per-class input cache for the suite: hash each test class's source and the modules it imports, keep the last green hash, and rerun only classes whose inputs changed, with every class on a manifest change. That makes a full-suite run proportional to the delta, but dynamic imports, file reads, ports and environment stay invisible to the graph, so a missed class is the risk. Compare it with the scoped selector and decide whether the cache is worth building. [Selector](../scripts/tests/scoped_selection.py), [staleness](../scripts/shared/staleness.py). ~1 h to design, ~4-6 h to build

## Testing (needs model runs)
Capability or quality checks that need the model stack. Not failures.

- [ ] Judge the Q2_K and Q4_K_M encoder pair on quality: both 5 s clips were saved with effectively equal timing and peak, so watch the two and record which keeps. ~15 min

- [ ] Measure the combined `draft-mtp,ngram-mod` drafter now enabled on `qwen4` on ngram-heavy code and at 64K: the 32K fresh-prose pair picked llama.cpp (45.4 against Strata's 40.7 warm decode), but ngram made no drafts there and the 64K arms are unmeasured. [Model memory](../scripts/config/notes/MODEL-MEMORY.md), [coding agents](../scripts/benchmarks/coding_agents/README.md). ~30 min

- [ ] Add Cohere Transcribe 2.0 and Nano to the ASR roster once a runtime carries them: check for an AudioCpp conversion first, otherwise decide on a `transformers` main-server arm, then add the catalog entry, profile and leaderboard row and screen against 03-2026 on English, noisy and multilingual clips. [Leaderboard](../scripts/config/asr/leaderboard_group.json), [profiles](../scripts/config/asr/file_profiles.py), [evaluation](asr/ASR-EVALUATION.md). ~1-2 h plus the download

## Unattended
Code work that runs here without a live model.

- [ ] Grow the speech workspace into the one screen for every default stack: add image generation (ComfyUI, sd.cpp) in the same shape as the ASR and TTS arms, keep one settings contract, and cover the new controls with the front-end wiring check plus a comparison case beside [audiocpp_comparison.cjs](../scripts/tests/cases/audiocpp/audiocpp_comparison.cjs). [Speech page](../scripts/tests/ui/speech.html), [launcher](../scripts/launchers/launcher_speech.py). ~4-6 h

## Nice to have, deferred
Quality comparisons and swaps that wait on time, a release or an install. Not failures.

- [ ] Judge Inkling 2 Mini on harder tasks against the 27B: the 32K Pi tasks passed on both builds, hard-task quality is unmeasured, and mainline still rejects the DSpark drafter on a vocab mismatch. [Ranking](../scripts/benchmarks/CODING-ENGINE-RANKING.md). ~1 h


- [ ] Screen Strata against 27B on harder coding and output-format tasks, and verify turn-budget cleanup: rerun the pair on the current bundle (app 0.2.18, engine 0.1.64), not the 0.1.60 row. [Ranking](../scripts/benchmarks/CODING-ENGINE-RANKING.md). ~1 h

- [ ] Re-measure Qwen4 `qwen4-repo` now that IQ4_XS is the shared model: the 32768 step is gone, so the repo-work arm's context may be usable rather than a representation check. ~30 min
- [ ] Measure Inkling 2 Mini on Strata at 32K over long coding tasks: the 2026-12-04 load-and-answer probe only established that the 32K profile starts and replies. Cold prefill, sustained decode and VRAM headroom are unmeasured. [Profile](../scripts/config/strata/inkling.json), [tuning](../scripts/config/strata/TUNING.md). ~1 h
- [ ] Add a comparison row for RustingStrata and LexiEngine. Neither is installed: RustingStrata needs a Vulkan 1.3 driver with subgroup 32 (or fixed 64), device-coherent memory for CPU-resident experts, and tunable `STRATA_VK_*` switches. LexiEngine ships as a USB image or a Linux/WSL install, so Windows means WSL2 with GPU passthrough. Both speak an OpenAI-compatible API, so the `--engine endpoint` arm of `benchmark_coding_engines` is the one to point at them. Their caveats are in [the engine notes](../scripts/benchmarks/inference_engines/README.md). ~2 h

