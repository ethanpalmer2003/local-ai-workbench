# Working rules index

Every session starts with [AGENTS.md](AGENTS.md). Each subject below covers one question, so the core document
links here rather than restating a rule.

## Public and private

This workbench is already public. The private overlay at `data/local_overlay/` is always private and covers
the private audit rules, the publish order and the local inputs. The gate still runs its tree scan.

| Read when | Document |
| --- | --- |
| Writing or changing code | [CODE.md](rules/CODE.md) |
| Changing or relying on a default | [DEFAULTS.md](rules/DEFAULTS.md) |
| Choosing a check and its level | [CHECKS.md](rules/CHECKS.md) |
| Looking for a symbol, a caller or matching text | [CODE-SEARCH.md](rules/CODE-SEARCH.md) |
| Placing a component, its key, or making a move | [FOLDERS.md](rules/FOLDERS.md) |
| Naming, sizing or placing a document | [NOTES-CONVENTIONS.md](rules/NOTES-CONVENTIONS.md) |
| Reviewing finished work | [review-questions](skills/custom/review-questions/SKILL.md) |
| Picking a skill | [SKILLS.md](SKILLS.md) |
| Reading an agent's hard limits | [RESTRICTIONS.md](rules/RESTRICTIONS.md) |
| Adding, removing or reviewing an audit exception | [EXCEPTIONS.md](rules/EXCEPTIONS.md) |
| A step failed and would repeat | [failure-modes](skills/custom/failure-modes/SKILL.md) |
| A harness tool call was denied, or the sandbox behaved oddly | [HARNESS.md](rules/HARNESS.md) |
| Windows host notes and Linux backstops | [windows harness](rules/windows/README.md), [Linux rules](rules/HARNESS.md) |
| Changing workbench UI, tables, filters or shared launch ownership | [WORKBENCH.md](rules/WORKBENCH.md) |
| A scan was refused before it ran | [DEEP-SCAN-GUARD.md](rules/DEEP-SCAN-GUARD.md) |
| Forcing index-first retrieval | [AUTO-RAG.md](rules/AUTO-RAG.md) |
| Running under Codex | [windows/CODEX-HARNESS.md](rules/windows/CODEX-HARNESS.md) |
| Electron renders blank under a low integrity label | `skills/old/electron-blank-window/SKILL.md.archived` |

- Rules under `rules/` are always-on. Harness launchers write them into each host's generated configuration.
- A refused call names its guide instead of leaving a dead end. The deep-scan guard prints this index and [code search](rules/CODE-SEARCH.md), so a scan into `data/`, `frameworks/`, `trash/` or `state/` reaches the bounded alternative rather than a retry.
- Active task-triggered skills sit under [skills](skills/), one `SKILL.md` each. Archived skills under `skills/old` are not loaded. [SKILLS.md](SKILLS.md) is their catalog.
