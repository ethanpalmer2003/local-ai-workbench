# TODO

- Work that will happen: the decision is made and the owner is linked. Parked work lives in [deferred](../scripts/config/shared/deferred.yaml) and [engines](../scripts/config/shared/inference_engines.yaml).
- Entries do not authorize live tests, package changes or long runs. Upstream defects stay in [UPSTREAM](UPSTREAM-INDEX.md), evidence in [STATUS](../scripts/tests/notes/STATUS-INDEX.md).
- Each entry ends with a rough duration.
- Entries stay short: the decision or next step, one owner link, and a duration. Symptom and evidence detail live in that owner, not here.

## Fix broken engines and models
Engines, models and tools already in the set that failed when last tried. Diagnosis before new comparisons.

- [ ] Make the latest HRX stack see the GPU: `hrx-info` reports `amdgpu: 0 devices` with either ROCr DLL while HIP lists the RX 7800 XT, so ROCr/HAL enumeration is the next fault. Restore the missing `scripts/benchmarks/llamacpp/hrx/hrx_tensor_probe.cpp`, build upstream alone first, and keep `--with-fixes` for a later patched attempt. [HRX limits](../scripts/config/llamacpp/HRX.md). ~3 h

- [ ] Take the Loom device failure upstream once confirmed, then retry the comparison: reproduce with `loom_probe`, finish the CPU `task` path first to prove package and server, then try an explicit device document. Symptom and recorded evidence: [roster](../scripts/config/shared/inference_engines.yaml). ~2 h

- [ ] Validate Handy microphone selection, dictation and paste. `selected_microphone` is null and the last attempt captured 0 samples in 17 ms, so the device is the suspect. Model, VAD and hotkey are configured. ~30-45 min

- [ ] Finish live voice-practice checks on both chat consumers: pipelining, capture, playback and echo. Saved-PCM path passes. The browser mic returns audio requests but no transcript. [Scenario matrix](../scripts/launchers/asr/MULTIUSE-SCENARIOS.md). ~45-60 min

## Add or screen engines and models
New engines and models entering the set, screened before they earn a place.

- [ ] Add Cohere Transcribe 2.0 and Nano to the ASR roster once a runtime carries them: check for an AudioCpp conversion first, otherwise decide on a `transformers` main-server arm, then add the catalog entry, profile and leaderboard row and screen against 03-2026 on English, noisy and multilingual clips. [Leaderboard](../scripts/config/asr/leaderboard_group.json), [profiles](../scripts/config/asr/file_profiles.py), [evaluation](asr/ASR-EVALUATION.md). ~1-2 h plus the download

- [ ] Add a comparison row for RustingStrata and LexiEngine. Neither is installed: RustingStrata needs a Vulkan 1.3 driver with subgroup 32 (or fixed 64), device-coherent memory for CPU-resident experts, and tunable `STRATA_VK_*` switches. LexiEngine ships as a USB image or a Linux/WSL install, so Windows means WSL2 with GPU passthrough. Both speak an OpenAI-compatible API, so the `--engine endpoint` arm of `benchmark_coding_engines` is the one to point at them. Their caveats are in [the engine notes](../scripts/benchmarks/inference_engines/README.md). ~2 h

- [ ] Screen Qwen4-35B-A3B on the repo bug hunt, deferred until a slot is free: the injected-defect sandbox tasks under the default Pi/Strata stack, graded by the hidden check. [Bug hunt](../scripts/benchmarks/bug_hunt/README.md). ~1 h

- [ ] Look for an open-weight speech-to-speech model that fits the practice flow: none is known, hosted systems only in the comparison, and adopting one changes the practice pipeline. [Comparison](https://artificialanalysis.ai/speech-to-speech). ~30 min to recheck

- [ ] Try a decision model that grades answers for both setups: locally beside Pi on Qwen4, which keeps the loop offline but shares the GPU, and remotely under OpenChamber with a non-local model, which costs a network call per decision and no VRAM. [Coding agents](../scripts/benchmarks/coding_agents/README.md). ~1-2 h to screen

- [ ] Try ComfyUI with the Triton backend and INT8-Fast-ROCM enabled: startup is clean on gfx1101 as of 2026-12-09, but executing an INT8 workflow and its speed against native attention are untested. [Bootstrap](../bat/browser/comfyui/comfyui_bootstrap.bat). ~1-2 h

## Measure engines and models
Working engines and models measured for quality, speed, or accuracy. Not failures.

- [ ] Measure multilingual/noisy accuracy and microphone latency: capture produced no transcript, and only the English clips have been scored although the pinned corpus carries twenty each of English, Spanish, French and Japanese. [Evaluation](asr/ASR-EVALUATION.md), [coverage inventory](../scripts/benchmarks/asr/coverage.py). ~45-60 min

- [ ] Judge the Q2_K and Q4_K_M encoder pair on quality: both 5 s clips were saved with effectively equal timing and peak, so watch the two and record which keeps. ~15 min

- [ ] Measure the combined `draft-mtp,ngram-mod` drafter now enabled on `qwen4` on ngram-heavy code and at 64K: the 32K fresh-prose pair picked llama.cpp (45.4 against Strata's 40.7 warm decode), but ngram made no drafts there and the 64K arms are unmeasured. [Model memory](../scripts/config/notes/MODEL-MEMORY.md), [coding agents](../scripts/benchmarks/coding_agents/README.md). ~30 min

- [ ] Re-measure Qwen4 `qwen4-repo` now that IQ4_XS is the shared model: the 32768 step is gone, so the repo-work arm's context may be usable rather than a representation check. ~30 min

## Work on my own code
This repo's own tooling, checks, and screens.

- [ ] Evaluate a per-class input cache for the suite: hash each test class's source and the modules it imports, keep the last green hash, and rerun only classes whose inputs changed, with every class on a manifest change. That makes a full-suite run proportional to the delta, but dynamic imports, file reads, ports and environment stay invisible to the graph, so a missed class is the risk. Compare it with the scoped selector and decide whether the cache is worth building. [Selector](../scripts/tests/scoped_selection.py), [staleness](../scripts/shared/staleness.py). ~1 h to design, ~4-6 h to build

- [ ] Revisit the suite slow floor after the first full-suite `[SUITE] slow:` output: 2.0 s was kept on gate-section medians, suite classes are unmeasured at full scale. [Runner](../scripts/tests/run.py). ~15 min

- [ ] Grow the speech workspace into the one screen for every default stack: add image generation (ComfyUI, sd.cpp) in the same shape as the ASR and TTS arms, keep one settings contract, and cover the new controls with the front-end wiring check plus a comparison case beside [audiocpp_comparison.cjs](../scripts/tests/cases/audiocpp/audiocpp_comparison.cjs). [Speech page](../scripts/tests/ui/speech.html), [launcher](../scripts/launchers/launcher_speech.py). ~4-6 h

- [ ] Confirm QMD MCP after a server restart: in-session status should report `needsEmbedding: 0` under EmbeddingGemma-2, matching the CLI's embedded vectors. ~5 min

- [ ] Deferred, low priority: give the deep-scan rule an operating-system backstop. The profile guard binds only harnesses that load it, so another harness can still walk `data/` and `frameworks/`. Options are an ACL denying the agent process read access there, or one allowing only named subpaths, each proved in a fresh shell as the agent user. [Deep scan guard](../harness/policies/deep_scan.js). ~2 h plus the decision
