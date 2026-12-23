# TODO

- Work that will happen: the decision is made and the owner is linked. Deferred work lives in [deferred](../scripts/config/shared/deferred.yaml) and [engines](../scripts/config/shared/inference_engines.yaml).
- Entries do not authorize live tests, package changes or long runs. Upstream defects stay in [UPSTREAM](UPSTREAM-INDEX.md), evidence in [STATUS](../scripts/tests/notes/STATUS-INDEX.md).
- Each entry ends with a rough duration.
- Entries stay short: the decision or next step, one owner link, and a duration. Symptom and evidence detail live in that owner, not here.

## Measure engines and models
Engines, models and tools already in the set that still need live measurement or end-to-end validation.

- [ ] One live microphone session: finish live voice-practice on both chat consumers and measure microphone latency. [Scenarios](../scripts/launchers/speech/asr/MULTIUSE-SCENARIOS.md). ~2 h live

- [ ] Optimize Glimmer 1.5 if its initial screen performs well: Q4 KV cache is reportedly nearly free. Source: https://www.reddit.com/r/LocalLLaMA/comments/1ypfqdi/muse_glimmer_15_q4_kv_cache_is_basically_free/ [Profiles](../scripts/config/llamacpp/profiles.py). ~1-2 h

- [ ] Test Qwen4 at Q5_K_S before any default change. IQ4_XS is the current default. The Q5 main
  shard scales IQ4 by 1.262x and reuses the shared Q8 PLE. Measure decode, prefill and VRAM at 32K
  and 128K. [Model memory](../scripts/config/notes/MODEL-MEMORY.md). ~1 h

## Add or screen engines and models
New engines and models entering the set, screened before they earn a place.

- [ ] Watch Inkling for a newer release: Inkling 2 Mini does not run here, so revisit when a new model or runtime support lands. [Model families](../scripts/config/models/README.md). ~15 min

- [ ] Add comparison rows for RustingStrata and LexiEngine. Both need Linux or WSL2 and accept `--engine endpoint` in `benchmark_coding_engines`. [Engine notes](../scripts/benchmarks/inference_engines/README.md). ~2 h

- [ ] Try a decision model and measure whether it improves task performance: local beside Pi on Qwen4, or remote under OpenCode. [Coding agents](../scripts/benchmarks/coding_agent/README.md). ~1-2 h

- [ ] Screen Open WebUI over the local `/v1` links, local-only with data on this PC. Check phone dictation over HTTPS. [Workbench](../scripts/launchers/workbench/README.md). ~1-2 h

- [ ] Execute an INT8-Fast-ROCM workflow once a local safetensors LTX UNET exists. Triton matched baseline with no gain on 2026-12-10. [TUNING](../scripts/config/comfyui/TUNING.md). ~1-2 h

## Work on my own code
This repo's own tooling, checks, and screens.

- [ ] Deferred: Linux validation on Mint 27 (released 2026-12-18, 22.3 fallback): run [Linux setup and validation](linux/SETUP-AND-VALIDATION.md) and record results in owners it names. ~half day live

- [ ] Audit silent drops in proxies and launchers. ignored inputs must print where they happen. [Proxy](../scripts/launchers/sdcpp/proxy.py). ~2-3 h

- [ ] Trial the response self-check reminder timing: start-once now. if replies still bloat, deliver per context build and wire dsh. [Response check](../harness/policies/response_check.js). ~30 min

- [ ] Deferred: give the deep-scan rule an OS backstop, since other harnesses can still walk `data/` and `frameworks/`. Prove an ACL option in a shell. [Deep scan](../harness/policies/deep_scan.js). ~2 h


- [ ] Review the pstack poteto-mode skill as a candidate [AGENTS.md](../.agents/AGENTS.md) rule. Source: https://github.com/cursor/plugins/blob/main/pstack/skills/poteto-mode/SKILL.md. ~30 min

- [ ] Decide a FLUX 3 Klein prompt upsampler: official pup model (6.7 GB w4a8) or hand-written full captions. Qwen Turbo takes plain briefs. [sd.cpp README](../scripts/config/sdcpp/README.md). ~30 min



