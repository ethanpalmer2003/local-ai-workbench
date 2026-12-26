# Agent restrictions

What limits an agent in this workspace, what enforces each limit, and where the rule is written. The
enforcement and the prose are deliberately separate: a rule a hook enforces is listed here so a reader does not
have to find it in three trees. The whole list prints: `python -m scripts.review.registries.restrictions`.

| Restriction | Enforced by | Written in |
| --- | --- | --- |
| No recursive scan of a measured heavy local tree or a folder above one | the `deep_scan` policy, enforced by the [guard-deep-scan](../../harness/guard-deep-scan/index.js) profile plugin, which refuses the command before it runs | [harness](../../harness/README.md), [deep scan](DEEP-SCAN-GUARD.md) and [code search](CODE-SEARCH.md) |
| Search reads tracked files: `git grep`, `git ls-files`, or a graph tool, never a filesystem walk from the root | the same plugin plus the measured guidance | [code search](CODE-SEARCH.md) |
| The code and embedding indexes are snapshots, so a commit refreshes them | `refresh-indexes` post-commit hook | [code search](CODE-SEARCH.md) |
| Formatting, lint, spelling, punctuation, the gate and the suite before a commit and on the periodic full pre-push run | `.pre-commit-config.yaml` hooks (`gate-scoped`, `suite-scoped`, `push-checks`) | [checks](CHECKS.md) |
| The full section list and their levels: what fails, what warns | `python -m scripts.review` | [checks](CHECKS.md), [review](../../scripts/review/README.md) |
| Framework installs, model downloads, deletion, persistent services and runs over five minutes need approval | the agent contract, read by the harness in `.agents/` | [AGENTS](../AGENTS.md) |
| A harness sandbox denial is a policy, not a bug: report it, never retry around it | the harness profile, and the workarounds recorded for it | [harness](HARNESS.md) |
| Paths outside this repository ask before OpenCode reads or edits them | launcher-generated OpenCode `external_directory` permission | [harness](HARNESS.md) |
| Non-local LLM sessions compact at half their context window | each active harness launcher sets its equivalent threshold: OpenCode `compaction.buffer`, Pi/Oppi reserve, Goose threshold, Codex token limit and FreeHand threshold | [harness](HARNESS.md) |
| Low-integrity processes crash Electron apps, so the launcher label matters | the launcher, which checks the label before starting | low integrity: `.agents/skills/old/electron-blank-window/SKILL.md.archived` |
| Personal terms must not reach the tree or the history | the overlay's private audit, run by the gate | [private audit](../../scripts/review/audit/private_scan.py) |
| A directory's role decides what may live in it | the layout section of the gate | [folders](FOLDERS.md) |
| A tracked file past the host's per-file cap is refused before the push | the layout section's large-file guard | [layout](../../scripts/review/checks/layout.py), [failures](../skills/custom/failure-modes/SKILL.md) |
| A failed step names its root cause and the guard that stops it repeating | the agent contract and the failure table | [failures](../skills/custom/failure-modes/SKILL.md) |
| No multi-line code through a shell command, no content rewrite through a shell, no `git add -A` | the agent contract and the harness page. The push then proves the content | [harness](HARNESS.md) |
| One owner per fact | the gate's single-owner tokens and the review questions | [code](CODE.md), [review](../skills/custom/review-questions/SKILL.md) |
| One way per job: no structural copy or second same-verb writer for one store | the gate's one-way audit | [code](CODE.md), [review](../skills/custom/review-questions/SKILL.md) |
| Only the newest run per capability case and the newest two gate reports survive. Older regenerable evidence is pruned | `state_cleanup.prune_generated`, run at the end of every gate run | [retention](../../scripts/tools/maintenance/state_cleanup.py) |
| A handoff bundle needs a clean, current recorded full validation | the builder names the failed or stale stage and writes no bundle | [handoff](../../scripts/review/tools/handoff.py) |
| Live, slow and paid checks are opt-in. A TODO entry or a saved result never authorizes one | the agent contract | [checks](CHECKS.md) |
| A model is changed, moved or removed through `model_admin`, which edits the owning catalog, regenerates `ids.py`, rewrites references and trashes the weights | the agent contract, plus the catalog test | [tools](../../scripts/tools/README.md) |
| Raw file deletion is refused at the harness and redirected to trash or pruned temp files | `delete_guard.js` in the shared refusal chain | [harness](../../harness/README.md) |
| Installation respects each entry's aged-adoption window | the updater and model-download gates defer or land on aged targets | [aged adoption](../../scripts/download/README.md#aged-adoption) |
| New or expanded audit exceptions need explicit user approval before the approved snapshot changes | the exceptions approval gate and snapshot check | [exceptions](EXCEPTIONS.md) |

Two of these are harness-level rather than repository-level: the profile plugin and the file sandbox. They travel
with the harness, so a session that loads a different profile can walk the trees the guard protects. The
[TODO entry](../../notes/TODO.md) on an operating-system backstop is that gap.
