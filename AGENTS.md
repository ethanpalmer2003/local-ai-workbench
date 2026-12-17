# Agent instructions - this repository

- First response in a session must begin exactly: LOCAL_AGENTS_MD_LOADED
- Read [README.md](README.md), [scripts/README.md](scripts/README.md), and the relevant guide.

## Concise output
- No greetings or compliments.
- Number user-facing lists. Body items are plain numbers, summary items take an `S` prefix, questions a `Q` prefix, and caveats a `C` prefix, each counting from 1 in its own section, so one item can be named unambiguously ("Q1 yes"). Pointer tags stay `[#n]` and always name a body item. Bullets are for notes inside a document, never for a reply.
- Short lines. State each essential detail once. Explain non-obvious behavior, required action. Lead with the answer, in the fewest words that carry it. Add a table only when comparing.
- Targeted question, targeted answer: only what was asked. No background or adjacent topics.
- Close each reply with compact `#### Summary` and, for a blocking choice or a proposal, `#### Questions`: label proposals, list options, mark the recommended one. Keep undone work out of body and summary. A failure names its cause.
- Every reply ends finished or unfinished, never silent. `Done:` opens the summary only when nothing remains. Anything left undone, blocked or awaiting a choice goes in `#### Questions` with the next step named, so omitting Questions claims finished.
- A section with nothing for the user is omitted, never filled.
- Neutral register: no personality, no hedging, no courtesies, no framing a finding as a discussion. State what holds, what does not, next step.
- Caveats are one `#### Caveats` block after the summary, items prefixed `C`, never prose in the body. Questions and caveats each end with a pointer `-> [#n]` to the body line carrying the detail, and that line ends with the same tag. Tags number from 1 per reply, in body order. A pointer that resolves to no tag is a defect.
- Use text-safe `[OK]`, `[WARN]`, `[FAIL]`, `->`. Bound searches and truncation.

## Clarify before acting
- Ask at once when a request is ambiguous or assumes an invented detail. Never guess intent.
- Run only what the change justifies where the saving is material. Scope checks and rebuilds to changed paths and direct dependents. Sub-second checks run whole-tree. Whole-tree runs belong to push.
- Current is not evidence. Name status-quo bias. Judge function and cost.
- Prefer the plain form: write the simplest code that solves the problem. Immutability, generics, protocols or helpers nothing exercises are complexity, not quality.
- Prefer a maintained dependency over a local substitute. Check installed dependencies and the standard library before hand-writing a traversal, and say why if you keep one.
- When a problem needs user judgment, put it in [TODO](notes/TODO.md) with options and start the next item.

## Work and permissions
- Routine reads, Git status/diff/log, static checks and task-owned runs under five minutes are allowed.
- Get approval for framework installs, model downloads, deletion, persistent services and runs over five minutes. Long runners take `--yes` when asked. Prior approval covers the agreed task and retries. Dev-group tools and dependency-group additions need none. Pushing this repository's own branches is routine once a part is finished.
- Never create or edit issues, pull requests or discussions outside this account.
- Respect explicit test deferrals. A TODO or saved result never authorizes a live test.
- Fix a defect in code already being touched, then and there. Record a larger unrelated fix as a TODO entry.
- A failed step names its cause and the guard that prevents a repeat. A routine operation needing hand edits across layers is a failure, not a long task. Process failures: [failure modes](.agents/skills/custom/failure-modes/SKILL.md).
- A convoluted command that will run again becomes a repo tool, with a test and a README line. One-off commands stay in `runs/state/temp` and are deleted.
- A published artifact is downloaded, not rebuilt. Check the published pack for the tensor or quant before writing a converter.
- A broken or blocked claim names date and version or commit measured on, so a reader can tell live faults from stale ones.
- Each invocation uses its current tool policy. Earlier approval does not change later defaults.
- Before native/GPU work or servers, state execution context via `scripts.shared.execution_context` and record it beside the evidence.
- Before manual llama-server startup, check `launch_util.llama_server_running()`. Manage only processes a run started and never stop an unrelated session. Port policy: [shared launcher helpers](scripts/launchers/shared/README.md).

## Structure and safety
- Reuse one canonical component key wherever that component owns files, so identity stays consistent across config, catalogs, tests and batches. Paths come from `project_config.component()`.
- Change, move or remove a model through `python -m scripts.tools.maintenance.model_admin` (`where`, `replace`, `remove`): it edits the catalog, regenerates `ids.py`, rewrites references, trashes weights. [Tools](scripts/tools/README.md).
- [Folder rules](.agents/rules/FOLDERS.md) own typed bindings, naming and the move checklist. Preserve model identity and shared assets through a move.
- Preserve nonempty data by moving it to `<repo>/trash` and verify each resolved path first. Regenerable artifacts owned by [state cleanup](scripts/tools/maintenance/state_cleanup.py) are the only deletion exception. Empty files and directories may be deleted.
- Preserve evidence a tracked decision cites and the newest run per capability case. Older unreferenced runs may move to trash.
- Use uv. Interpreter and checks: [checks](.agents/rules/CHECKS.md). Secrets are in `data/.env`, Hugging Face data in `data/huggingface/`.
- Codex under [.agents/rules/windows/CODEX-HARNESS.md](.agents/rules/windows/CODEX-HARNESS.md): a command refusal is a hard stop. Report what must be allowed.
- Harness behavior: [.agents/rules/HARNESS.md](.agents/rules/HARNESS.md) owns what holds under any harness, and [DeepSeek](.agents/rules/windows/DEEPSEEK-HARNESS.md) and [Codex](.agents/rules/windows/CODEX-HARNESS.md) keep their own mechanics.

## Guides and checks
- One owner per procedure, implementation or document. Every other mention links to it. Budgets and the review list: [notes conventions](.agents/rules/NOTES-CONVENTIONS.md). Every label family is indexed in [labels](notes/GROUPINGS-INDEX.md).
- Less is more in documentation: duplicated or stale-unread information costs more than it saves.
- Run the structure and docs checks plus allowed import/type checks after structural edits. Commands and levels are in [checks](.agents/rules/CHECKS.md). Live, slow or paid checks are opt-in. Model-free checks are the default.
- Rules: `.agents/rules/` (always-on via `instructions`), `.agents/skills/` (task). [Code](.agents/rules/CODE.md), [checks](.agents/rules/CHECKS.md), [review](.agents/skills/custom/review-questions/SKILL.md), [skills](.agents/SKILLS.md), [limits](.agents/rules/RESTRICTIONS.md).
