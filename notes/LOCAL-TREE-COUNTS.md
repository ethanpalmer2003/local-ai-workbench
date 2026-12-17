# Local tree counts

Measured 2026-12-17 with `python -m scripts.review.tools.tree_sizes --measure` plus one tree pass per
top-level folder. Counts include hidden and ignored files and follow no links. The repository total is
**585,149 files** across 14 top-level trees and the root files. Rerun the command before relying on a
count as current.

| Top-level path | Files | GB |
| --- | ---: | ---: |
| `frameworks/` | 452,599 | 29.37 |
| `runs/` | 54,113 | 5.16 |
| `data/` | 28,286 | 263.82 |
| `.venv/` | 20,038 | 0.62 |
| `trash/` | 19,329 | 5.26 |
| `graphify-out/` | 7,441 | 0.37 |
| `scripts/` | 2,164 | 0.02 |
| `.git/` | 958 | 0.02 |
| core tracked roots and root files | 221 | 0.04 |
| `.commandcode/`, `.zed/` | 4 | 0.00 |

The deep-scan blocklist is the measured hotspot set, not every ignored tree. These are the blocked
subtrees and their measured counts:

| Blocked tree | Files | GB |
| --- | ---: | ---: |
| `frameworks/llm/llamacpp` | 208,492 | 6.84 |
| `frameworks/comfyui` | 87,059 | 12.37 |
| `frameworks/coding_agent` | 89,063 | 2.77 |
| `frameworks/llm/strata` | 30,515 | 0.64 |
| `frameworks/asr/whispercpp` | 13,160 | 1.30 |
| `frameworks/audiocpp/additions` | 11,780 | 0.65 |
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
| `trash` | 19,329 | 5.26 |

Small siblings inside those parents stay searchable: `frameworks/llm/avalon` (6,859), `data/benchmarks`
(2,756), `data/refs` (741), `data/local_overlay` (354), `runs/tests` (2,428), `runs/state/logs` (145),
`runs/state/shared` (178), `graphify-out/wiki` (789) and all of `scripts/` (2,164). The repeating names
`.git`, `.venv*`, `node_modules`, `__pycache__` and `.ruff_cache` stay heavy wherever they appear.
`harness/overlay`, `.commandcode`, `.zed` and `.strata-mcp` are small and are not scan blocks. Privacy
rules belong to publishing and never to local scanning. The guard and its ancestor matching are owned by
[the deep-scan guide](../.agents/DEEP-SCAN-GUARD.md).
