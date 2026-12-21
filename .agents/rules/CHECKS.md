# Checks

## Environment

- Interpreter `uv run --no-sync python`. A restricted uv cache needs `UV_CACHE_DIR=<repo>/runs/state/cache/shared/uv`.
- Dependencies are declared in `pyproject.toml` and locked in `uv.lock`. CPU torch/torchaudio use the PyTorch CPU index.

## Commands

- `python -m scripts.review.checks.layout` checks structure `.docs` documents `.comments` rejects every Python comment except a first-line shebang `.expression` rejects a condition nesting operators three levels deep.
- `basedpyright --level error` catches type/name contracts. Syntax compilation alone is not enough. Run from `<repo>` with the project environment and a normal-token invocation, or dependency discovery reports false missing imports.
- `python -m scripts.review` runs the content gate at a hook stage only. `local state` runs at commit, the environment sections at the periodic full push, and `--local` runs both by hand. Commit instead: the hook runs the touched sections scoped. `scripts/review/windows/check_repo.bat` runs the full push-stage content gate.
- An import smoke check starts no suite, model, GPU or service.

## When

- A commit checks what it is recording: `--commit` reads the index against `HEAD`, so unstaged edits cannot widen it and earlier commits do not rerun. The scoped gate and suite follow ruff, codespell and the punctuation pass. `types` defers to push. `dead code`, `inventory` and `advisories` run on the periodic full push. Five seconds for a code change, seconds for prose.
- Both stages run fast to slow: lint, format, codespell and punctuation, then the gate, then the suite, and pre-commit stops at the first failing hook. Inside the gate the measured-slowest sections start first in parallel, so a green run costs one batch. A cheap failure does not cancel work already running. Medians: `python -m scripts.review.registries.gate_times`.
- To collect every finding, push when full checks are due or run validate. The validate runner `--yes` runs native and live stages through failure into one summary. Hooks stay fail-fast.
- Commit then push is the fast default: normal pushes skip the periodic full run. The pre-push hook runs the full gate and suite every 20 pushes or 24h since the last full run. A full run outside commit and the due pre-push hook asks for consent. `AI_CONSENT=1` confirms it unattended. `bat/windows/land.bat -m "message"` stages, commits through scoped hooks, and pushes.
- Pre-push schedule state is `runs/state/shared/full-run.json`, keyed by HEAD so one push counts once and a failed run stays due. Explicit full runs compose commit verdicts.
- Full gate and suite runs ignore `--yes`. Only hook stages and scoped suite modes (`--staged`, `--uncommitted`, `--unpushed`) select them by hand. The deny list derives from `consent.MANUAL_ENTRIES`, removing an entry lets `--yes` unlock it. Single test files are exempt.
- The suite is a feedback loop: one import hop from the change. No Python path runs none. Comments and docstrings too. Manifest edits ([registry](../../scripts/tests/registry.py), runner, selection) force the manifest test modules instead of every class.
- Types check changed non-test modules. Importers and tests wait for periodic push. `--commit` reads the index against `HEAD`, the periodic full push checks the whole tree, and an empty set runs every section. `--local` runs the machine gate, and `--all` runs both. Each section records its seconds under `runs/state/logs/shared/review/`.
- Staleness has one owner per question: which files to read and what moved since upstream is [file sets](../../scripts/shared/file_sets.py), git only. Whether inputs still match a recorded run is [staleness](../../scripts/shared/staleness.py), content only, backing the live-suite stamps and the validation cache. Evidence age is an age rule beside the evidence.
- Live and measure work is scheduled from [TODO](../../notes/TODO.md), never part of a code change. Levels: [tool inventory](../../scripts/review/TOOLS.md#levels).
- Periodic audits run by hand, never in the gate: [tool inventory](../../scripts/review/TOOLS.md#periodic-audits).
- Prove a live configuration in seconds first: paths, ports, mode flags, one short request. A misconfiguration must fail immediately.
- Slow live tests run in a staying-open console. Wait for the user before another.
- GPU metrics are sampled lower bounds. Missing PIDs or counters are not zero.
- Performance runners use `BenchmarkLifecycle`, separating setup/load/warmup/cleanup and ranking only completed resident requests. Owner: [benchmark contract](../../scripts/benchmarks/README.md).

## Review

- Answer the ten [review questions](../skills/custom/review-questions/SKILL.md) against the change. They are the checklist this section used to describe.
- Read the latest [checkpoint](../../notes/REVIEWS.md). Focus on changed contracts.
- Trace startup, readiness, requests, cleanup and process ownership. Check error propagation.
- Check component keys, directory roles/types and config prefixes against [folder rules](FOLDERS.md). Judge sparse-folder audit findings by ownership.
- Report findings, checks run and remaining limits.
