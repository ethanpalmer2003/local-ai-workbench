# TODO

- Work that will happen: the decision is made and the owner is linked. Deferred work lives in [deferred](../scripts/config/shared/deferred.yaml), [engines](../scripts/config/shared/inference_engines.yaml) and [Linux work](../scripts/config/shared/linux/linux_work.yaml).
- Entries do not authorize live tests, package changes or long runs. Upstream defects stay in [UPSTREAM](UPSTREAM-INDEX.md), evidence in [STATUS](../scripts/tests/notes/STATUS-INDEX.md).
- Each entry ends with a rough duration.
- Entries stay short: the decision or next step, one owner link, and a duration. Symptom and evidence detail live in that owner, not here.

## Measure engines and models
Engines, models and tools already in the set that still need live measurement or end-to-end validation.

- [ ] One live microphone session: finish live voice-practice on both chat consumers and measure microphone latency. [Scenarios](../scripts/launchers/speech/asr/MULTIUSE-SCENARIOS.md). ~2 h live

- [ ] Optimize Glimmer 1.5 if its initial screen performs well: Q4 KV cache is reportedly nearly free. Source: https://www.reddit.com/r/LocalLLaMA/comments/1ypfqdi/muse_glimmer_15_q4_kv_cache_is_basically_free/ [Profiles](../scripts/config/llamacpp/profiles.py). ~1-2 h

- [ ] Find a recent but lightweight coding benchmark to sit beside the frozen polyglot set. [Benchmarks](../scripts/benchmarks/README.md). ~1 h

- [ ] Trial Fish Realtime 1 (`realtime1-mini-thinker`) as a speech-to-text LLM on the multilingual language-practice setup, paired with a streaming TTS model for S2S. [New models](../scripts/config/models/NEW-MODELS.md). ~2 h

- [ ] Test Qwen4 at Q5_K_S before any default change. IQ4_XS is the current default. The Q5 main
  shard scales IQ4 by 1.262x and reuses the shared Q8 PLE. Measure decode, prefill and VRAM at 32K
  and 128K. [Model memory](../scripts/config/notes/MODEL-MEMORY.md). ~1 h

- [ ] Trial the AMD-focused engines on the RX 7800 XT: Caldera (Linux and Windows), Crimson (Linux, experimental RDNA3), hipfire (Linux and Windows where a route exists), and Radiance (Linux, RDNA3 gfx110x); build Carnelian for gfx1101 as the Strata comparison. [Engines](../scripts/config/shared/inference_engines.yaml). ~4 h

- [ ] Trial TabbyAPI (ExLlamaV3) on Linux with matching ROCm 10.0 + torch 2.13 wheels or a source build on stable ROCm 10.2 or older; avoid 10.3/10.4 nightlies. [Engines](../scripts/config/shared/inference_engines.yaml). ~1 h

- [ ] Compare Fluid Speech Pro with Parakeet TDT v3 on the local speech corpus. [Parakeet](../scripts/launchers/speech/asr/PARAKEET.md). ~30 min

## Watch for releases
Upstream releases to screen when they land. Model families are tracked in [NEW-MODELS](../scripts/config/models/NEW-MODELS.md).

- [ ] Trial NemoChonk Nano 95B-A7B when out of preview or Strata supports it, in a quant fitting 32 GB RAM and 16 GB VRAM; watch pruned Diet GGUFs that remove Mistral 5 dead weights. [New models](../scripts/config/models/NEW-MODELS.md). ~1 h

- [ ] If torchvulkan ComfyUI#18282 merges, trial `--vulkan` beside ROCm here: same workflows, time and VRAM. Source: https://github.com/Comfy-Org/ComfyUI/pull/18282 [ComfyUI](../scripts/config/comfyui/README.md). ~2 h

## Work on my own code
This repo's own tooling, checks, and screens.

- [ ] Decide a tool that keeps non-GitHub state in sync between the two checkouts, e.g. a framework removed in one is removed in both. [Linux setup](linux/SETUP-AND-VALIDATION.md). ~30 min
- [ ] Decide whether latest LLM test evidence should go to GitHub as one latest-only JSON per purpose
  so Windows and Linux can compare without the shared data drive; a superseded result replaces its
  entry instead of adding another. [Workbench](../scripts/launchers/workbench/README.md). ~30 min

- [ ] Deferred: prove the [OS access backstop](../.agents/rules/HARNESS.md) in a shell: one area for outside-repo paths and deep-scan trees, on Windows and Linux. ~2 h


- [ ] Review pstack poteto-mode against our rules. Taken: unslop, technical-writing, no-comments, prove-it, laziness. Missing: playbooks, worker kickoff. [AGENTS.md](../.agents/AGENTS.md). ~30 min

- [ ] Trial poteto noodle and brainmaxxing, in a scratch copy first, adjusted to be harness-agnostic: AGENTS.md, not CLAUDE.md. Sources: https://github.com/poteto/noodle https://github.com/poteto/brainmaxxing [AGENTS.md](../.agents/AGENTS.md). ~1 h

- [ ] Decide prompt rewriting per image model: FLUX pup (w4a8) or hand-written captions. Qwen PE-T2I/PE-I2I or hand-written. [sd.cpp README](../scripts/config/sdcpp/README.md). ~30 min

## Work that needs the Linux OS
Work that needs both checkouts seen together, run from Linux.

- [ ] Try the Linux HRX routes on the RX 7800 XT: Avalon's `hrx-avalon-1222` manylinux_2_28 runtime (`AVALON_HRX=1`) and the AMD-Ecosystem/llama.cpp prebuilt HRX tarball; check device discovery and one request. [HRX](../scripts/config/llamacpp/windows/HRX.md). ~2 h

- [ ] Sync Linux and Windows Workbench autostart from Linux: compare systemd unit with the Windows logon task, including logging, port and enabled state. [Linux setup](linux/SETUP-AND-VALIDATION.md). ~30 min
