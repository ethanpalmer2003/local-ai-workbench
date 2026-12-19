# TODO

- Work that will happen: the decision is made and the owner is linked. Deferred work lives in [deferred](../scripts/config/shared/deferred.yaml) and [engines](../scripts/config/shared/inference_engines.yaml).
- Entries do not authorize live tests, package changes or long runs. Upstream defects stay in [UPSTREAM](UPSTREAM-INDEX.md), evidence in [STATUS](../scripts/tests/notes/STATUS-INDEX.md).
- Each entry ends with a rough duration.
- Entries stay short: the decision or next step, one owner link, and a duration. Symptom and evidence detail live in that owner, not here.

## Measure engines and models
Engines, models and tools already in the set that still need live measurement or end-to-end validation.

- [ ] One live microphone session: finish live voice-practice on both chat consumers and measure microphone latency. [Scenarios](../scripts/launchers/speech/asr/MULTIUSE-SCENARIOS.md). ~2 h live

## Add or screen engines and models
New engines and models entering the set, screened before they earn a place.

- [ ] Add comparison rows for RustingStrata and LexiEngine. Both need Linux or WSL2 and accept `--engine endpoint` in `benchmark_coding_engines`. [Engine notes](../scripts/benchmarks/inference_engines/README.md). ~2 h

- [ ] Try a decision model and measure whether it improves task performance: local beside Pi on Qwen4, or remote under OpenCode. [Coding agents](../scripts/benchmarks/coding_agent/README.md). ~1-2 h

- [ ] Screen Open WebUI over the local `/v1` links, local-only with data on this PC. Check phone dictation over HTTPS. [Workbench](../scripts/launchers/workbench/README.md). ~1-2 h

- [ ] Execute an INT8-Fast-ROCM workflow once a local safetensors LTX UNET exists. Triton matched baseline with no gain on 2026-12-10. [TUNING](../scripts/config/comfyui/TUNING.md). ~1-2 h

## Work on my own code
This repo's own tooling, checks, and screens.

- [ ] Deferred: Linux validation on Mint 22.3 or 27 (Mint 27 pending release): run [Linux setup and validation](linux/SETUP-AND-VALIDATION.md) and record results in owners it names. ~half day live

- [ ] Deferred: give the deep-scan rule an OS backstop, since other harnesses can still walk `data/` and `frameworks/`. Prove an ACL option in a shell. [Deep scan](../harness/policies/deep_scan.js). ~2 h


- [ ] Review the pstack poteto-mode skill as a candidate [AGENTS.md](../.agents/AGENTS.md) rule. Source: https://github.com/cursor/plugins/blob/main/pstack/skills/poteto-mode/SKILL.md. ~30 min

- [ ] Decide D3 test-purpose folders with no component. Register, exempt, or move under `cases/shared/`. Audit reports only. ~1 h
- [ ] Decide D6 missing mirrors. Optional, declared-required, or all-eight-required. Audit reports only. ~1 h
- [ ] Decide D8 nested speech leaves. Leaves never mirror, or full mirrors per leaf. ~1 h


