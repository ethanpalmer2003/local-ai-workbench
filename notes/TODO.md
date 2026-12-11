# TODO

- Work that will happen: the decision is made and the owner is linked. Parked work lives in [deferred](../scripts/config/shared/deferred.yaml) and [engines](../scripts/config/shared/inference_engines.yaml).
- Entries do not authorize live tests, package changes or long runs. Upstream defects stay in [UPSTREAM](UPSTREAM-INDEX.md), evidence in [STATUS](../scripts/tests/notes/STATUS-INDEX.md).
- Each entry ends with a rough duration.
- Entries stay short: the decision or next step, one owner link, and a duration. Symptom and evidence detail live in that owner, not here.

## Fix broken engines and models
Engines, models and tools already in the set that failed when last tried. Diagnosis before new comparisons.

- [ ] Parked: HRX zero-device enumeration. The updated stack builds with all four registry fixes, but the new candidate lists amdgpu 0 and rdna 0 devices (task 1) and rdna://1 creation is NOT_FOUND in the IREE HAL amd driver. File only on instruction, with the Loom evidence, or when upstream Windows validation lands. [HRX limits](../scripts/config/llamacpp/HRX.md). ~2 h

- [ ] Parked: two Loom faults. (1) `amdf-info` sees `rdna://1` with `Activation: OK` but 0 queue families, so `--list_devices=amdgpu` is empty and `loom-serve rdna://1` dies `NOT_FOUND`. (2) The cached Qwen2.5 0.5B port fails `LOWERING/045` on `task` and `vulkan` alike, proving package and server while isolating port lowering. File only on instruction, then retry the comparison. Evidence: [roster](../scripts/config/shared/inference_engines.yaml). ~2 h

- [ ] One live microphone session: validate Handy selection, dictation and paste (device suspect, 0 samples on the last attempt), finish live voice-practice on both chat consumers (pipelining, capture, playback, echo), and measure microphone latency in the same sitting. [Scenario matrix](../scripts/launchers/asr/MULTIUSE-SCENARIOS.md). ~2 h live with you

## Add or screen engines and models
New engines and models entering the set, screened before they earn a place.

- [ ] Add a comparison row for RustingStrata and LexiEngine. Neither is installed: RustingStrata needs a Vulkan 1.3 driver with subgroup 32 (or fixed 64), device-coherent memory for CPU-resident experts, and tunable `STRATA_VK_*` switches. LexiEngine ships as a USB image or a Linux/WSL install, so Windows means WSL2 with GPU passthrough. Both speak an OpenAI-compatible API, so the `--engine endpoint` arm of `benchmark_coding_engines` is the one to point at them. Their caveats are in [the engine notes](../scripts/benchmarks/inference_engines/README.md). ~2 h

- [ ] Try a decision model that grades answers for both setups: locally beside Pi on Qwen4, which keeps the loop offline but shares the GPU, and remotely under OpenChamber with a non-local model, which costs a network call per decision and no VRAM. [Coding agents](../scripts/benchmarks/coding_agents/README.md). ~1-2 h to screen

- [ ] Execute an INT8-Fast-ROCM workflow: the Triton backend matched baseline at 480 with no gain on 2026-12-10 ([TUNING](../scripts/config/comfyui/TUNING.md)), but the INT8 loader needs a safetensors LTX UNET and only the GGUF UNET is local. ~1-2 h once a safetensors UNET is local

- [ ] Speech-to-speech: no current options as of 2026-12-10. [Deferred](../scripts/config/shared/deferred.yaml) records why and what would unpark it. ~30 min to recheck

## Measure engines and models
Working engines and models measured for quality, speed, or accuracy. Not failures.

- [ ] Score the full 80-clip corpus per language: Cohere 2.0 and Nano resident leaderboard over all pinned clips (20 each en/es/fr/ja), ending the English-only scoring. [Evaluation](asr/ASR-EVALUATION.md). ~1 h

- [ ] Regenerate the Q2_K and Q4_K_M encoder clip pair into `data/output/video/judgment/encoder-pair/` as a new generation folder (cleanup keeps the newest two generations per judgment case and trashes the rest), then judge which keeps. ~15 min to judge once clips exist

- [ ] Make Qwen4 rewrite correctness measurable: on 2026-12-10 every arm graded failed because the model echoes reference files past the 256-token workload cap, while decode measured +11-13% over MTP-only. Fix the workload cap or grading so correctness can be judged. [TUNING](../scripts/config/llamacpp/TUNING.md). ~1 h

## Work on my own code
This repo's own tooling, checks, and screens.

- [ ] Grow the speech workspace into the one screen for every default stack: add image generation (ComfyUI, sd.cpp) in the same shape as the ASR and TTS arms, keep one settings contract, and cover the new controls with the front-end wiring check plus a comparison case beside [audiocpp_comparison.cjs](../scripts/tests/cases/audiocpp/audiocpp_comparison.cjs). [Speech page](../scripts/tests/ui/speech.html), [launcher](../scripts/launchers/launcher_speech.py). ~4-6 h

- [ ] Paused: Live Linux validation on Mint 22.3: run the checklist in [Linux setup and validation](LINUX-SETUP-AND-VALIDATION.md) and record results in the owners it names. ~half day live

- [ ] Fix the rename scan pruning any folder named `frameworks`: it skips `scripts/download/frameworks`, so references there need a hand fix after a rename (the platform matrix link on 2026-12-10). Prune workspace trees at the root only and rework the scan-scope test to match. [rename_path](../scripts/tools/maintenance/rename_path.py). ~1 h

- [ ] Deferred, low priority: give the deep-scan rule an operating-system backstop. The profile guard binds only harnesses that load it, so another harness can still walk `data/` and `frameworks/`. Options are an ACL denying the agent process read access there, or one allowing only named subpaths, each proved in a fresh shell as the agent user. [Deep scan guard](../harness/policies/deep_scan.js). ~2 h plus the decision

