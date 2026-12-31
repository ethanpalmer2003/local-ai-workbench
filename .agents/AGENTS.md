# Agent instructions - this repository

- Read [workspace README](../README.md), [rules index](README.md), [scripts README](../scripts/README.md), and the relevant guide.

## Concise output
- No greetings or compliments.
- Number user-facing lists: body plain, summary `S`, questions `Q`, caveats `C`, each counting from 1 per section, so items name unambiguously ("Q1 yes"). Pointer tags `[#n]` name body items. Bullets belong inside documents, never replies. A single sentence needs no number.
- Short lines. State each essential detail once. Explain non-obvious behavior, required action. Lead with the answer, in the fewest words that carry it. Add a table only when comparing.
- Targeted question, targeted answer: only what was asked. No background or adjacent topics.
- Close each reply with compact `#### Summary` and, for a blocking choice or a proposal, `#### Questions`: label proposals, list options, mark the recommended one. Keep undone work out of body and summary. A failure names its cause.

### Every reply ends finished

- Every reply ends finished or unfinished, never silent. `Done:` opens the summary only when nothing remains. Undone, blocked or waiting work goes in `#### Questions` with the next step.
- A section with nothing for the user is omitted, never filled.
- Neutral register: no personality, no hedging, no courtesies, no framing a finding as a discussion. State what holds, what does not, next step.
- Caveats are one `#### Caveats` block after the summary, prefixed `C`, never prose in the body. Each caveat ends with a pointer `-> [#n]` to its body line, which ends with the same tag. Tags count from 1 per reply in body order. An unresolved pointer is a defect.
- Disposition: fix what needs no input before replying. `#### Caveats` holds only what is not fixable now, with its blocker. `#### Questions` holds only choices needing the user.

### Use text-safe [OK], [WARN]

- Use text-safe `[OK]`, `[WARN]`, `[FAIL]`, `->`. Bound searches and truncation.

## Clarify before acting
- Ask at once when a request is ambiguous or assumes an invented detail. Never guess intent.
- Scope checks to changed paths and direct dependents. Sub-second checks run whole-tree. Whole-tree runs belong to push.
- Current is not evidence. Name status-quo bias. Judge function and cost.
- Prefer the plain form: write the simplest code that solves the problem. Immutability, generics, protocols or helpers nothing exercises are complexity, not quality.
- Prefer a maintained dependency over a local substitute. Check installed dependencies and the standard library before hand-writing a traversal, and say why if you keep one.

### When a problem needs

- When a problem needs user judgment, put it in [TODO](../notes/TODO.md) with options and start the next item.

## Work and permissions
- Routine reads, Git status/diff/log, static checks and task-owned runs under five minutes are allowed.
- Get approval for framework installs, model downloads, deletion, persistent services and runs over five minutes. Long runners take `--yes` when asked. Prior approval covers the task and retries. Dev-group tools, dependency-group additions and pushing own branches once finished need none.
- Never create or edit issues, pull requests or discussions outside this account.
- Respect explicit test deferrals. A TODO or saved result never authorizes a live test.
- Fix a defect in code already being touched, then and there. Record a larger unrelated fix as a TODO entry.

### A failed step names

- A failed step names its cause and the guard that prevents a repeat. Record a meaningful or hard-to-catch public or private failure in `data/local_overlay/.agents/rules/FAILURES.md`; a simple slip fixed on sight stays out. Process failure patterns: [failure modes](skills/custom/failure-modes/SKILL.md).
- A convoluted repeatable command becomes a repo tool with test and README line. One-offs stay in `runs/temp/scratch`, then deleted.
- A published artifact is downloaded, not rebuilt. Check the published pack for the tensor or quant before writing a converter.
- A broken or blocked claim names its date and version or commit.
- Each invocation uses its current tool policy. Earlier approval does not change later defaults.

### Before native/GPU work or

- Before native/GPU work or servers, state execution context via `scripts.shared.execution_context` and record it beside the evidence.
- Before manual llama-server startup, check `launch_util.llama_server_running()`. Manage only own processes. Port policy: [shared launcher helpers](../scripts/launchers/shared/README.md).

## Structure and safety
- Reuse one canonical component key wherever that component covers files, so identity stays consistent across config, catalogs, tests and batches. Paths come from `project_config.component()`.
- Change, move or remove a model through `python -m scripts.tools.maintenance.model_admin` (`where`, `replace`, `remove`): it edits the catalog, regenerates `ids.py`, rewrites references, trashes weights. [Tools](../scripts/tools/README.md).
- [Folder rules](rules/FOLDERS.md) own typed bindings, naming and the move checklist. Preserve model identity and shared assets through a move.
- Preserve nonempty data by moving it to `<repo>/trash` and verify each resolved path first. Regenerable artifacts owned by [state cleanup](../scripts/tools/maintenance/state_cleanup.py) are the only deletion exception. Empty files and directories may be deleted.
- Preserve evidence a tracked decision cites and the newest run per capability case. Older unreferenced runs may move to trash.

### Use uv. Interpreter and checks

- Use uv. Interpreter and checks: [checks](rules/CHECKS.md). Secrets are in `data/.env`, Hugging Face data in `data/huggingface/`.
- Codex under [.agents/rules/windows/CODEX-HARNESS.md](rules/windows/CODEX-HARNESS.md): a command refusal is a hard stop. Report what must be allowed.
- Harness behavior: [.agents/rules/HARNESS.md](rules/HARNESS.md) covers what holds under any harness, and [Codex](rules/windows/CODEX-HARNESS.md) keeps its own mechanics.

## Guides and checks
- One owner per procedure, implementation, fact or document. Every other mention links to it, including defaults, current picks and counts, even in tables. Budgets and the review list: [notes conventions](rules/NOTES-CONVENTIONS.md). Every label family is indexed in [labels](../notes/GENERATED-GROUPINGS.md).
- One way per job: one canonical implementation and entry point. A second helper, writer or schema is a defect. [code](rules/CODE.md), [audit](../scripts/review/tools/one_way.py).
- Less is more in documentation: duplicated or stale-unread information costs more than it saves.
- Run the structure and docs checks plus allowed import/type checks after structural edits. Commands and levels are in [checks](rules/CHECKS.md). Live, slow or paid checks are opt-in. Model-free checks are the default.
- Rules: `.agents/rules/` (always-on via `instructions`), `.agents/skills/` (task). [Code](rules/CODE.md), [checks](rules/CHECKS.md), [review](skills/custom/review-questions/SKILL.md), [skills](SKILLS.md), [limits](rules/RESTRICTIONS.md).
