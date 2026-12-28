# Component maintenance

Per-component install and update specifics. Commands, categories and the HRX note stay in
[UPDATES.md](UPDATES.md) , applied under the shared check/apply, verification and logging rules described
there. What each family targets, and what this machine ran, is the [platform matrix](PLATFORMS.md) .

| Component | Maintenance |
| --- | --- |
| Parakeet CPU/Vulkan | Official Windows releases `--only asr/parakeetcpp`. The streaming library is the release's `lib-win-cpu` asset installed into `cpu-stream/`, so no local build is pinned. [models/commands](../../launchers/speech/asr/PARAKEET.md) |
| Whisper current Vulkan | `--only asr/whispercpp/vulkan-build`. Source build with the normal check/apply plan, and `bat/windows/build_frameworks.bat --only whisper` recompiles the newest checkout without checking upstream. Older source and build trees move to trash after a successful install |
| llama.cpp Vulkan | Official assets. ASR and coding share one install. Build ids `vulkan`, `rocm-lemonade`, `rocm-rdna` and `vulkan-stable` update from their releases. `vulkan-stable` follows the latest stable tag's linked nightly build, so no fixed pin replaces it |
| rdna-boosts | The patch set comes from `patches.tar.gz` on the newest release of `stew675/llama-cpp-rdna-boosts`, tag recorded in its `release.json`, so [the build](llamacpp/windows/rdna_build.py) applies a named patch set instead of whatever `origin/main` held. It checks out that release's `base` commit first, so a new patch release names its own llama.cpp commit |
| Loom | `ROCm/hrx-system` releases: the release-profile `hrx-loom` wheel into `frameworks/llm/loom/sdk` (instrumented `+debug`/`+tracy`/`+asan` wheels are not selected), plus the standalone `loom-serve` and `amdf-info` executables |
| AudioCpp | Vulkan and the official ROCm release zip active (`--only audiocpp/rocm`). eSpeak/MeCab under `audiocpp/additions/` update from their own sources. The eSpeak NG MSI is unpacked with `msiexec /a` for its DLL and data. The MeCab DLL comes from the newest `mecab-python3` Windows wheel on PyPI. [Kokoro setup](../../launchers/speech/both/audiocpp/README.md) |
| sd.cpp | ROCm/Vulkan updated. The ROCm launch loads its HIP maths libraries and kernels from the shared runtime on PATH. Service selection remains in configuration |
| Pi | Single package manifest. Applying may install/remove enabled packages/extensions |
| FreeHand | Source checkout `microsoft/FreeHand`. `update_frameworks --only coding_agent/freehand`, then `build_frameworks --build --only freehand`. [launcher](../../launchers/coding_agent/README.md) |
| Paseo | Disabled (`in_use=False`). [Launcher](../../launchers/coding_agent/README.md) |
| Strata | Not checked here at all: the app updates its own engine, control and desktop bundle. Update it inside Strata |
| PolyStrata | Source checkout under `frameworks/llm/polystrata`. Run its own `--update` for engine and packages, with `--data-dir data/polystrata` for model storage |
| RustingStrata | Release binary in `frameworks/llm/rustingstrata`. Reads existing GGUFs directly |
| Avalon | Deferred, not merely unused: llama.cpp fork (`freriadoc/Avalon`) cloned and compiled by hand with cmake, and its `deferred_reason` explains why the screen was dropped. Its one local commit duplicated upstream #33 (`close()` on Linux only in `ggml/src/ggml-cuda/moe-cache.cu`) and was dropped on 2026-12-10 when the rebase conflicted. Local commits or a dirty tree report a manual merge and block the pull. updates fast-forward only clean sources. Configure by hand with cmake against the therock dist `rdna_build` uses (amdclang compilers, `GGML_HIP=ON`, `GGML_HIP_NO_VMM=ON`, `GPU_TARGETS=gfx1101`, Release). A pulled commit is reported as still needing a build, which `bat/windows/build_frameworks.bat --build --only avalon --yes` runs |
| ComfyUI | Delegated updater, run attached so its exit code becomes this run's result. Owned config sync is separate |
| Model servers | `frameworks/llm/` groups the language-model engines. KoboldCpp installs from GitHub, unpacking its release once into its install folder so starts run `koboldcpp-launcher` without temp extraction. Lemonade Server uses its own launcher and runner, while LocalAI and Text generation WebUI are not installed. None has a catalog row, so [inference_engines.yaml](../../config/shared/inference_engines.yaml) records why the uninstalled two wait |
| gaiacpp | Official per-OS release asset into `frameworks/coding_agent/gaiacpp`. The desktop UI installer is not tracked. The agent calls Lemonade Server for the model. [LLM engines](../../benchmarks/inference_engines/LLM-ENGINES.md) |

## Review tools

Three catalog rows are review utilities rather than engines. They install under
`frameworks/benchmarks/<name>` and are checked with the rest of the catalog.

| Entry | Asset | Run it with |
| --- | --- | --- |
| `benchmarks/jscpd` | Target-specific release archive | `bat/windows/checks/review_jscpd.bat` (`.sh` mirror on Linux) |
| `benchmarks/codecharta` | Target-specific release archive | `bat/windows/checks/review_codecharta.bat` (`.sh` mirror on Linux) |
| `benchmarks/typescript` | npm package `typescript` | [TypeScript review check](../../review/checks/typescript.py) |

- `jscpd_report` covers the ignore list, the 80-token floor and the report path. It turns jscpd's
  non-zero exit into a summary, because finding clones is the report rather than a failure.
- `codecharta --write` emits a CC.json with `rloc` per file, an `imports` edge per tracked import, and
  `incoming` per module. Load `runs/shared-state/generated/shared/codecharta/cc.json` in the app for the tree
  and dependency views.
- An `in_use=False` row is dropped before `--only`, so these three stay active to remain installable.
- `jscpd_report` is the duplicates gate section and `typescript` is the typescript gate section.
  `codecharta` stays outside the gate: a hub file is a review question, not a defect.

## Routes that never update here

`llamacpp/source`, `coding_agent/goose`, `coding_agent/paseo` and `coding_agent/deepseek` are `in_use=False`.
The RDNA build checks out its patch release baseline and applies patches only when built. Every other entry
updates from its own release.
