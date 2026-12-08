# Failure modes

- Two kinds of blocker. A content failure (written code, a document, a generated file) is caught by the suite and the gate, so it blocks a commit or a push. A process failure (how a step is run, read or moved around the repo with) has no natural check, so it is recorded here with the symptom and its replacement.
- When a step fails, name its root cause before continuing, and add a deterministic guard when one exists. A rule alone is the fallback, never the first answer.
- A routine operation that needs hand edits across more than one layer is a process failure even when it finishes. The tooling gap is the root cause, so it gets a row here and a TODO for the guard. A model swap, rename or move that should be one command is the common case.
- Rows live under one of two sections. **Guarded** means a check, policy, gate section or shared helper refuses the mistake without anyone remembering the rule. **Unguarded** means the replacement is a rule a reader follows, so it can still be repeated. A row moves up the day a guard lands, and links the file that holds it.

## Guarded

| Symptom | Root cause | Guard |
| --- | --- | --- |
| A commit carries app-written state (logs, run scripts, connection configs) | `git add -A` stages whatever the tree contains | [layout.py](../scripts/review/checks/layout.py) refuses an indexed file that matches an ignore rule |
| A committed file imports a module the repository does not have | `git add -u` stages modified paths only, so a new file stayed untracked while the edit that names it was staged | [layout.py](../scripts/review/checks/layout.py) refuses an import the index does not carry |
| A push is rejected for a file past the host limit | An exported bundle or patch was committed unchecked | [layout.py](../scripts/review/checks/layout.py) refuses a tracked file over the limit before the push |
| A tracked shortcut carried a machine path into history | A binary file was committed as if it were content | [layout.py](../scripts/review/checks/layout.py) refuses a tracked symlink, whose blob carries the target path |
| A validation stage is stale the moment its run ends | The recorded fingerprint was captured before a stage updated what a later stage reads | [stage_runner.py](../scripts/tools/stage_runner.py) re-reads each stage's inputs after it runs |
| A search walks `frameworks/` or `data/` for minutes, or is refused outright | A recursive scan named an ignored tree | [deep_scan.js](../harness/policies/deep_scan.js) refuses the scan and names `locate_files` |
| A `glob` pattern or a `-Recurse` listing inside `frameworks/`, `data/` or `state/` times out | The pattern matches at any depth, so naming an ignored tree is already the unbounded walk | [deep_scan.js](../harness/policies/deep_scan.js) covers `glob` and `grep` too |
| Ran the full gate and suite by hand before committing | The hooks were going to run them anyway: pre-commit runs the scoped gate and suite, pre-push the full set | [full_runs.js](../harness/policies/full_runs.js) refuses the command |
| Answered from a whole-tree walk instead of the indexes | Reached for `Get-ChildItem -Recurse` before `cbm_search` or `query_graph` | [deep_scan.js](../harness/policies/deep_scan.js) refuses the walk |
| Non-ASCII punctuation in a doc edit | Typed an en-dash where the repo requires ASCII | [typography.py](../scripts/review/checks/typography.py) and [semicolons.py](../scripts/review/checks/semicolons.py) refuse the characters |
| Wrote a throwaway relaunch script for a service that already has a launcher | Reached for `launch_module` in a scratch file instead of the stack's own entry point | [launcher_scripts.js](../harness/policies/launcher_scripts.js) refuses a script outside the repository that calls the launchers |
| A long run showed no output while it worked, so its progress looked stalled | The command was piped through `Select-Object -Last N`, which buffers every line until the process exits | [output_pipes.js](../harness/policies/output_pipes.js) refuses that pipe on a known long runner |
| A local engine probe polled for minutes and still reported nothing | The loop waited for a ready signal that only appears on success, while the status endpoint had already reported a registration error it never read | [probe_scripts.js](../harness/policies/probe_scripts.js) refuses a foreground wait past two minutes without a repository runner |
| `git checkout -- <path>` restored a backup over uncommitted work | The command discards every change to that path, not just the edit being undone | [destructive_git.js](../harness/policies/destructive_git.js) refuses `checkout --path`, `restore`, `reset --hard` and `clean -f` |
| A commit aborts with "files were modified by this hook" | `ruff format` rewrote the staged file, so what pre-commit recorded no longer matched the tree | [format_py.py](../scripts/review/format_py.py) names each rewritten file and the restage step |
| A history scan reported files that no push can ever carry | It read every ref, and harness scratch refs hold old copies of the tree | [private_scan.py](../scripts/review/audit/private_scan.py) passes the caller's arguments through unchanged, so the scan's own `--branches --tags` scope is the contract. The scan lives in the overlay, so this repo cannot test it |
| A temp-dir test fails on files the test just wrote | Assertions sit outside the `with TemporaryDirectory` block, after cleanup removed them | [paths.py](../scripts/tests/shared/paths.py) yields a path that names the mistake when read after the block |
| A generated file was written to a path built from the module's own location | `Path(__file__).parent / "notes/page.md"` resolves beside the script, so the write succeeds into an untracked folder while the tracked copy stays stale | [layout.py](../scripts/review/checks/layout.py) refuses any write target built from `__file__` |
| A generated page drifted, or landed somewhere else, with nothing comparing it | The generator wrote its page and returned success without a `--check` mode, so a stale page was never read | [generated_page.py](../scripts/shared/generated_page.py) is the one comparison step every writer calls |
| A tracked file was rendered from a set that included the local overlay | A writer trusted the models a caller passed, so overlay labels reached the tracked catalog and were staged for a public push | [catalog.py](../scripts/config/models/catalog.py) raises on an overlay label before the temp file is written |
| A `python -c` search over the parsed tree ran for minutes and answered nothing | A brute-force sweep (2,048 subsets times 2,139 functions) was written to settle a question two named cases would have decided, and inline `python -c` also mangles its quoting in a shell | [inline_python.js](../harness/policies/inline_python.js) refuses inline Python carrying a newline or nested quotes, and refuses a program that parses the tree and then loops over combinations or a range. Write the measurement to `runs/state/temp/` when one is really needed |
| Two table rows were written on one line | A missing newline merged them, so one entry rendered as an unreadable row and the second vanished from the scan | [docs.py](../scripts/review/checks/docs.py) refuses a row whose cell count differs from its header |
| A routine model swap took hand edits in the launcher, a report tool, tests and docs | `model_admin` rewrote label strings, but a llama.cpp profile stored a basename and assumed `coding_models`, so a cross-owner move could not resolve its weights | [llamacpp_profiles.py](../scripts/launchers/llamacpp/llamacpp_profiles.py) stores a catalog label, and [model_sync.py](../scripts/download/models/model_sync.py) resolves it, so `remove --to` rewrites one label |

## Unguarded

No check reads these yet. A row moves to `Guarded` when a guard lands, linked to the file that holds it.

| Symptom | Root cause | Replacement |
| --- | --- | --- |
| A list keeps an entry that was meant to be removed | A line filter that silently matches nothing | Grep the text after the removal, and make the filter assert the count it expects before it writes |
| A commit that a hook refused still reads as a success, and the new commit is missing | `git commit ...; git log` reports the exit code of the last command in the chain | Run the commit alone, or chain with `&&`, then confirm `git log --oneline -1` names the new commit |
| A `pwsh` call that lists the whole tree costs 20-40 s | An unbounded glob or listing over the whole tree | `Select-Object -First N`, `-Name`, or scope the path to one folder |
| The same command re-run three times with the same failure | No root cause was named before the retry | Stop, read the message once, name the cause, then change the command |
| Re-ran an 80 s suite to read a number that scrolled past | stdout treated as the record instead of the artifact | Read `artifacts/summary.json` and the closing `[SUITE]`/`[OUTPUT]` lines |
| A new test fails on first run against the author's own helper | Asserted an imagined outcome instead of tracing the logic | Hand-trace the kept and removed sets, then assert the exact list |
| Iterated on a doc budget through full gate runs | Edited blind, one word at a time, paying a gate per attempt | Count first with the docs word counter directly, then run the gate once |
| Scratch scripts pile up in `runs/state/temp` | One-off probes written into the tree and left there | Scratch goes to `$env:TEMP` or is deleted the same session |
| Implemented a placement, then reverted it on stated preference | Guessed at a judgment call (junction vs real dir) instead of asking | When two placements both work, ask with the question tool before implementing |
| Polled a launcher job for minutes after the stack was already serving | A supervising launcher blocks until shutdown, so its job running is the healthy state, not a pending one | Read readiness from ports, health and `/v1/models`. Rule: [proxies and launchers](../scripts/launchers/PROXIES.md) |
| Re-ran a whole-history scan between each fix | Each pass cost 25 to 90 seconds of CPU for one answer | Collect every term and path from one pass, fix them together, then scan once |
| A file moved between folders left its old copy behind in history | Only the current path was inverted, and the earlier path still held the content | Invert per historical path, or by name glob, so every copy goes at once |
| A rule was adopted for future cases while existing cases kept the old form | The change treated the new rule as advice, and effort decided the split | [review](REVIEW.md) asks the reader question, and the same change must convert every existing instance |
| A pending choice or demo sat in the body, and the user had to ask where it was | The reply read as a report, so the closing section was never added | [AGENTS.md](../AGENTS.md) owns the closing-section rule |
| A rewrite replaced nothing, and its exit code still said success | The generated rule file was written in text mode, so every line carried a CR and no pattern matched | Compare an object id before and after, never the exit code alone |

- A failing call is not a repository defect: look for its class above before retrying, and add a row when none fits. A retry of the same command is not a fix.
- Harness-specific symptoms - sandbox denials, low-integrity labels, the 60 s foreground cap, heredocs, `python -c` quoting and a long silent run - stay in [the harness page](HARNESS.md), which owns how this host behaves rather than how a step went wrong. The vendor mechanics stay in [DeepSeek Harness](DEEPSEEK-HARNESS.md) and [Codex](CODEX-HARNESS.md).
