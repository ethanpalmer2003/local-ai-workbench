# Local tree counts

Measured 2026-12-17 after the first-pass framework prune with
`python -m scripts.review.tools.tree_sizes --measure` plus one tree pass per top-level folder. Counts
include hidden and ignored files and follow no links. The repository total is **584,374 files** across
14 top-level trees and the root files. Trash holds the moved first-pass items until cleanup ages
them out. Rerun the command before relying on a count as current.

| Top-level path | Files | GB |
| --- | ---: | ---: |
| `frameworks/` | 276,962 | 24.27 |
| `trash/` | 194,978 | 10.36 |
| `runs/` | 54,204 | 5.17 |
| `data/` | 28,286 | 263.82 |
| `.venv/` | 20,038 | 0.62 |
| `graphify-out/` | 7,455 | 0.37 |
| `scripts/` | 2,164 | 0.02 |
| `.git/` | 65 | 0.02 |
| core tracked roots and root files | 218 | 0.04 |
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
| `runs/state/opencode` | 29,806 | 1.38 |
| `runs/state/strata` | 11,285 | 2.76 |
| `runs/state/coding_agent` | 6,443 | 0.30 |
| `runs/state/cache` | 2,180 | 0.22 |
| `graphify-out/cache` | 6,637 | 0.34 |
| `trash` | 194,978 | 10.36 |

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
ancestor matching are owned by [the deep-scan guide](../.agents/DEEP-SCAN-GUARD.md). Whisper now
trashes superseded source and build trees after a successful install, and state cleanup prunes stale
framework compiler caches on its cache schedule.
