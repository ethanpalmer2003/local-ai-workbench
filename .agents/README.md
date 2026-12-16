# Working rules index

Every session starts with [AGENTS.md](../AGENTS.md). Each subject below owns one question, so the root document
links here rather than restating a rule.

## Public and private

This workbench is already public. The private overlay at `data/local_overlay/` is always private and owns
the private audit rules, the publish order and the local inputs. The gate still runs its tree scan.

| Read when | Document |
| --- | --- |
| Writing or changing code | [CODE.md](CODE.md) |
| Choosing a check and its level | [CHECKS.md](CHECKS.md) |
| Looking for a symbol, a caller or matching text | [CODE-SEARCH.md](CODE-SEARCH.md) |
| Placing a component, its key, or making a move | [FOLDERS.md](FOLDERS.md) |
| Naming, sizing or placing a document | [NOTES-CONVENTIONS.md](NOTES-CONVENTIONS.md) |
| Reviewing finished work | [REVIEW.md](REVIEW.md) |
| Picking a skill | [SKILLS.md](SKILLS.md) |
| Reading an agent's hard limits | [RESTRICTIONS.md](RESTRICTIONS.md) |
| A step failed and would repeat | [FAILURES.md](FAILURES.md) |
| A harness tool call was denied, or the sandbox behaved oddly | [HARNESS.md](HARNESS.md) |
| Windows host harness notes | [windows harness](windows/README.md) |
| Running under DeepSeek dsh | [windows/DEEPSEEK-HARNESS.md](windows/DEEPSEEK-HARNESS.md) |
| A scan was refused before it ran | [DEEP-SCAN-GUARD.md](DEEP-SCAN-GUARD.md) |
| Forcing index-first retrieval | [AUTO-RAG.md](AUTO-RAG.md) |
| Running under Codex | [windows/CODEX-HARNESS.md](windows/CODEX-HARNESS.md) |
| Electron renders blank under a low integrity label | [windows/ELECTRON-LOW-INTEGRITY-CRASH.md](windows/ELECTRON-LOW-INTEGRITY-CRASH.md) |

- A refused call names its guide instead of leaving a dead end: the deep-scan guard prints this index and
  [code search](CODE-SEARCH.md), so a scan into `data/`, `frameworks/`, `trash/` or `state/` reaches the
  bounded alternative rather than a retry.
- Skills sit under [skills](skills/), one `SKILL.md` each. [SKILLS.md](SKILLS.md) is their catalog.
