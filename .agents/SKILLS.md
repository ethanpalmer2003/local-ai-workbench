# Project skills

- Format: one `skills/{third-party,custom}/<name>/SKILL.md` per skill, YAML frontmatter `name` + `description`, then the body. The description is the trigger: it is the only part loaded before a harness decides to read the body. Vendored skills live under `third-party/`. Our skills live under `custom/`.
- Loaded by: OpenCode and DeepSeek Harness, from project `.agents/skills` and global `~/.agents/skills`. DeepSeek also ranks `.dsh/skills` and custom dirs.
- Not loaded by harnesses without a skill loader. Codex is not installed here and shows no loader.
- This file sits beside `skills/` rather than inside it, so the skills root holds only skill folders.
- Put outcomes in the skill: a trigger, a decision order, and a link to its owner doc.

## Always-on rules live in

- Always-on rules live in `.agents/rules/` and `.agents/AGENTS.md`. OpenCode loads them through `.opencode/opencode.jsonc` `instructions`.

| Skill | Trigger |
| --- | --- |
| [code-review](skills/third-party/code-review/SKILL.md) | a heavier model reviews finished work before it is presented or merged |
| [deepseek-harness](skills/custom/deepseek-harness/SKILL.md) | tool call denied, path write/delete fails, piped child fails, shell edit corrupted a file |
| [docs-writing](skills/custom/docs-writing/SKILL.md) | create, edit or delete Markdown. A fact seems to need a new doc. Structure flags links or budgets |
| [electron-blank-window](skills/custom/windows/electron-blank-window/SKILL.md) | an Electron app renders blank or a Windows write/delete denial looks like a folder ACL |
| [failure-modes](skills/custom/failure-modes/SKILL.md) | a step fails and could repeat, or a failure table row is missing its guard |
| [review-questions](skills/custom/review-questions/SKILL.md) | reviewing a finished change against the repository review checklist |
| [strata-tuning](skills/custom/strata-tuning/SKILL.md) | make Strata faster, choose a profile, compare decode/prefill |
| [audit](skills/custom/audit/SKILL.md) | audit the repo for a class of problems, before deciding on a check |
