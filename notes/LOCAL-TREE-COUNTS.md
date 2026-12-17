# Local tree counts

Measured 2026-12-17 after the first-pass framework prune with
`python -m scripts.review.tools.tree_sizes --measure` plus one tree pass per top-level folder. Counts
include hidden and ignored files and follow no links. The repository total is **611,247 files** across
16 top-level trees and the root files. Trash holds the moved first-pass and retired app items until cleanup ages
them out. Rerun the command before relying on a count as current.

| Top-level path | Files | GB |
| --- | ---: | ---: |
| `frameworks/` | 276,962 | 24.27 |
| `trash/` | 208,043 | 12.13 |
| `runs/` | 67,750 | 7.55 |
| `data/` | 28,286 | 263.82 |
| `.venv/` | 20,038 | 0.63 |
| `graphify-out/` | 7,508 | 0.38 |
| `scripts/` | 2,181 | 0.02 |
| `.git/` | 255 | 0.02 |
| core tracked roots and root files | 220 | 0.04 |
| `.commandcode/`, `.zed/` | 4 | 0.00 |

The deep-scan blocklist is the measured hotspot set, not every ignored tree. These are the blocked
subtrees and their measured counts:

| Blocked tree | Files | GB |
| --- | ---: | ---: |
| `frameworks/llm/llamacpp` | 55,091 | 3.33 |
| `frameworks/comfyui` | 84,857 | 12.25 |
| `frameworks/coding_agent` | 89,063 | 2.77 |
| `frameworks/llm/strata` | 30,515 | 0.64 |
| `data/huggingface` | 1,840 | 223.14 |
| `data/windows` | 12,394 | 11.98 |
| `data/voices` | 10,016 | 1.04 |
| `data/output` | 152 | 2.27 |
| `data/videogen` | 20 | 24.70 |
| `runs/state/opencode` | 43,593 | 3.76 |
| `runs/state/strata` | 11,285 | 2.76 |
| `runs/state/coding_agent` | 6,443 | 0.30 |
| `runs/state/cache` | 2,180 | 0.22 |
| `graphify-out/cache` | 6,679 | 0.34 |
| `trash` | 208,043 | 12.13 |

## Framework hotspots

| Hotspot | Files | GB | Contents |
| --- | ---: | ---: | --- |
| `frameworks/coding_agent` | 89,063 | 2.77 | Deferred clients and active Pi |
| `frameworks/comfyui/rocm/python_env` | 81,488 | 11.31 | Active ComfyUI ROCm environment |
| `frameworks/llm/llamacpp` | 55,091 | 3.33 | Active builds and HRX checkouts |
| `frameworks/llm/strata` | 30,515 | 0.64 | Strata harness and control runtime |
| `frameworks/llm/llamacpp/additions/hrx` | 48,440 | 1.66 | HRX source checkouts, runtime and install only |
| `frameworks/coding_agent/nanocoder` | 22,257 | 0.25 | Deferred client install |
| `frameworks/coding_agent/pi` | 20,195 | 0.42 | Active client install |
| `frameworks/coding_agent/littlecoder` | 20,177 | 0.15 | Deferred client install |
| `frameworks/llm/strata/harness/node_modules` | 23,488 | 0.25 | Strata runtime dependencies |
| `frameworks/coding_agent/commandcode` | 18,545 | 0.56 | Unused client install |
| `frameworks/coding_agent/deepseek` | 7,883 | 1.13 | Deferred desktop client |
| `frameworks/llm/strata/control/python` | 5,524 | 0.22 | Strata runtime environment |
| `frameworks/llm/llamacpp/source` | 5,102 | 0.30 | Manual source workspace |
| `frameworks/asr/whispercpp` | 4,457 | 0.46 | Current `b5907` source and build |
| `frameworks/llm/llamacpp/rocm-lemonade` | 1,120 | 1.16 | Active ROCm engine |
| `frameworks/audiocpp/rocm` | 395 | 1.28 | Active ROCm release |
| `frameworks/audiocpp/vulkan` | 374 | 0.27 | Active Vulkan release |
| `frameworks/llm/avalon` | 6,859 | 0.67 | Deferred llama.cpp fork build and source |
| `frameworks/benchmarks/aider-polyglot` | 2,358 | 0.02 | Benchmark exercises |
| `frameworks/audiocpp/additions` | 449 | 0.03 | eSpeak NG and MeCab only |
| `frameworks/sdcpp` | 44 | 1.47 | ROCm and Vulkan engines |

The first pass moved 175,637 regenerable or retired files (~5.1 GB) to trash. It covered the HRX build
tree, llamacpp UI dependencies and build output, old Whisper versions, old AudioCpp source builds, the
sccache and Triton caches, and the retired fallback build. `frameworks/asr/whispercpp` (4,457) and
`frameworks/audiocpp/additions` (449) are now small enough to stay searchable.

Small siblings inside blocked parents stay searchable: `frameworks/llm/avalon` (6,859),
`data/benchmarks` (2,756), `data/refs` (741), `data/local_overlay` (354), `runs/tests` (2,428),
`runs/state/logs` (145), `runs/state/shared` (178), `graphify-out/wiki` (789) and all of `scripts/`
(2,164). The repeating names `.git`, `.venv*`, `node_modules`, `__pycache__` and `.ruff_cache` stay
heavy wherever they appear. `harness/overlay`, `.commandcode`, `.zed` and `.strata-mcp` are small and
are not scan blocks. Privacy rules belong to publishing and never to local scanning. The guard and its
ancestor matching are owned by [the deep-scan guide](../.agents/rules/DEEP-SCAN-GUARD.md). Whisper now
trashes superseded source and build trees after a successful install, and state cleanup prunes stale
framework compiler caches on its cache schedule.
