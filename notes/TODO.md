# TODO

- Work that will happen: the decision is made and the owner is linked. Parked work lives in [deferred](../scripts/config/shared/deferred.yaml) and [engines](../scripts/config/shared/inference_engines.yaml).
- Entries do not authorize live tests, package changes or long runs. Upstream defects stay in [UPSTREAM](UPSTREAM-INDEX.md), evidence in [STATUS](../scripts/tests/notes/STATUS-INDEX.md).
- Each entry ends with a rough duration.
- Entries stay short: the decision or next step, one owner link, and a duration. Symptom and evidence detail live in that owner, not here.

## Fix broken engines and models
Engines, models and tools already in the set that failed when last tried. Diagnosis before new comparisons.

- [ ] One live microphone session: validate Handy selection, dictation and paste (device suspect, 0 samples on the last attempt), finish live voice-practice on both chat consumers (pipelining, capture, playback, echo), and measure microphone latency in the same sitting. [Scenario matrix](../scripts/launchers/asr/MULTIUSE-SCENARIOS.md). ~2 h live with you

## Add or screen engines and models
New engines and models entering the set, screened before they earn a place.

- [ ] Add a comparison row for RustingStrata and LexiEngine. Neither is installed: RustingStrata needs a Vulkan 1.3 driver with subgroup 32 (or fixed 64), device-coherent memory for CPU-resident experts, and tunable `STRATA_VK_*` switches. LexiEngine ships as a USB image or a Linux/WSL install, so Windows means WSL2 with GPU passthrough. Both speak an OpenAI-compatible API, so the `--engine endpoint` arm of `benchmark_coding_engines` is the one to point at them. Their caveats are in [the engine notes](../scripts/benchmarks/inference_engines/README.md). ~2 h

- [ ] Try a decision model that grades answers for both setups: locally beside Pi on Qwen4, which keeps the loop offline but shares the GPU, and remotely under OpenChamber with a non-local model, which costs a network call per decision and no VRAM. [Coding agents](../scripts/benchmarks/coding_agents/README.md). ~1-2 h to screen

- [ ] Execute an INT8-Fast-ROCM workflow: the Triton backend matched baseline at 480 with no gain on 2026-12-10 ([TUNING](../scripts/config/comfyui/TUNING.md)), but the INT8 loader needs a safetensors LTX UNET and only the GGUF UNET is local. ~1-2 h once a safetensors UNET is local

## Measure engines and models
Working engines and models measured for quality, speed, or accuracy. Not failures.

- [ ] Regenerate the Q2_K and Q4_K_M encoder clip pair into `data/output/video/judgment/encoder-pair/` as a new generation folder (cleanup keeps the newest two generations per judgment case and trashes the rest), then judge which keeps. ~15 min to judge once clips exist

## Work on my own code
This repo's own tooling, checks, and screens.

- [ ] ComfyUI image generation with the Nova3D model: the ComfyUI video arm shipped on 2026-12-10, but this GGUF pack registers no all-in-one SDXL checkpoint loader and the Nova folder carries no separate clip files for a three-loader graph. Revisit if the pack gains CheckpointLoaderGGUF or separate clip artifacts land. [Speech page](../scripts/tests/ui/speech.html), [launcher](../scripts/launchers/launcher_speech.py). ~1 h once unblocked

- [ ] Paused: Live Linux validation on Mint 22.3: run the checklist in [Linux setup and validation](LINUX-SETUP-AND-VALIDATION.md) and record results in the owners it names. ~half day live

- [ ] Deferred, low priority: give the deep-scan rule an operating-system backstop. The profile guard binds only harnesses that load it, so another harness can still walk `data/` and `frameworks/`. Options are an ACL denying the agent process read access there, or one allowing only named subpaths, each proved in a fresh shell as the agent user. [Deep scan guard](../harness/policies/deep_scan.js). ~2 h plus the decision

