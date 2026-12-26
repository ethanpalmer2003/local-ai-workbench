# Project skills

- Format: one `skills/{third-party,custom}/<name>/SKILL.md` per skill, YAML frontmatter `name` + `description`, then the body. The description is the trigger: it is the only part loaded before a harness decides to read the body. Vendored skills live under `third-party/`, our active skills under `custom/`, and archived skills under `old/<name>/SKILL.md.archived` (never loaded).
- Loaded by: OpenCode, Pi, Oppi, Goose and Codex natively from project `.agents/skills`. FreeHand gets flattened copies in its user skills directory, synced by `scripts/config/coding_agent/skills.py`.
- MCP servers `graphify` and `qmd` are defined once in `scripts/config/coding_agent/mcp.py` and written to every harness that supports MCP.
- This file sits beside `skills/` rather than inside it, so the skills root holds only skill folders.
- Put outcomes in the skill: a trigger, a decision order, and a link to its owner doc.

## Always-on rules live in

- Always-on rules live in `.agents/rules/` and `.agents/AGENTS.md`. OpenCode loads them through `.opencode/opencode.jsonc` `instructions`.

| Skill | Trigger |
| --- | --- |
| [code-review](skills/third-party/code-review/SKILL.md) | a heavier model reviews finished work before it is presented or merged |
| [docs-writing](skills/custom/docs-writing/SKILL.md) | create, edit or delete Markdown. A fact seems to need a new doc. Structure flags links or budgets |
| [failure-modes](skills/custom/failure-modes/SKILL.md) | a step fails and could repeat, or a failure table row is missing its guard |
| [review-questions](skills/custom/review-questions/SKILL.md) | reviewing a finished change against the repository review checklist |
| [strata-tuning](skills/custom/strata-tuning/SKILL.md) | make Strata faster, choose a profile, compare decode/prefill |
| [audit](skills/custom/audit/SKILL.md) | audit the repo for a class of problems, before deciding on a check |

Archived skills: `skills/old/deepseek-harness/SKILL.md.archived` and `skills/old/electron-blank-window/SKILL.md.archived`.
