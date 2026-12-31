# Checks

## Environment

- Interpreter `uv run --no-sync python`. A restricted uv cache needs `UV_CACHE_DIR=<repo>/runs/shared-state/cache/shared/uv`.
- Dependencies are declared in `pyproject.toml` and locked in `uv.lock`. CPU torch/torchaudio use the PyTorch CPU index.

## Commands

- `python -m scripts.review.checks.layout` checks structure, docs, comments (no Python comments except a first-line shebang) and condition nesting over three levels.
- `basedpyright --level error` catches type and name contracts in hooks. Commit runs the scoped gate. push checks types on changed modules. Never run it by hand or substitute syntax compilation.
- `python -m scripts.review` runs the content gate only at a hook stage. `local state` and environment sections run at push. `--local` runs both by hand. Commit runs touched sections scoped. `bat/windows/checks/check_repo.bat` runs the full push-stage gate.
- An import smoke check starts no suite, model, GPU or service.

## When

- A commit checks what it is recording: `--commit` reads the index against `HEAD`. The scoped gate and suite follow ruff, codespell and punctuation. `types` defers to push. `dead code`, `inventory` and `advisories` run on periodic full pushes. Five seconds for a code change, seconds for prose.
- Both stages run fast to slow: lint, format, codespell and punctuation, then gate, then suite. pre-commit stops at the first failure. Inside the gate, measured-slowest sections run first in parallel, so a green run costs one batch and cheap failures do not cancel work already running. Medians: `python -m scripts.review.registries.gate_times`.
- To collect every finding, push when full checks are due or run validate. `--yes` runs native and live stages through failure into one summary. hooks stay fail-fast.
- Before editing, run `python -m scripts.tools.maintenance.sync_repo start`. it fetches, requires a clean tree and fast-forwards `main`. Pre-push refuses a branch behind `origin/main`. `land.py` rebases local commits. Commit then push is the fast default: normal pushes skip the periodic full run. pre-push runs the full Full gate and suite when the push schedule is due. A full run outside a hook stage asks for consent. `AI_CONSENT=1` confirms unattended. `bat/windows/land.bat -m "message"` stages, commits through scoped hooks and pushes.
- Pre-push schedule state is `runs/shared-state/shared/full-run.json`, keyed by HEAD so one push counts once and a failed run stays due. Explicit full runs compose commit verdicts.

### Full gate and suite

- Full gate and suite runs ignore `--yes`. Only hook stages and scoped suite modes (`--staged`, `--uncommitted`, `--unpushed`) select them by hand. The deny list derives from `consent.MANUAL_ENTRIES`. removing an entry lets `--yes` unlock it. Single test files are exempt.
- The suite is a feedback loop: one import hop from the change. no Python path runs none, comments and docstrings too. Manifest edits ([registry](../../scripts/tests/registry.py), runner, selection) force manifest test modules instead of every class.
- Types check changed non-test modules. importers and tests wait for periodic push. `--commit` reads the index against `HEAD`, periodic full push checks the whole tree, and an empty set runs every section. `--local` runs the machine gate and `--all` both. Sections record seconds under `runs/shared-state/logs/shared/review/`.
- Staleness has one owner per question: which files to read and what moved since upstream is [file sets](../../scripts/shared/file_sets.py), git only. Whether inputs still match a recorded run is [staleness](../../scripts/shared/io/staleness.py), content only, backing live-suite stamps and validation cache. Evidence age is an age rule beside the evidence.
- Live and measure work is scheduled from [TODO](../../notes/TODO.md), never part of a code change. Levels: [tool inventory](../../scripts/review/TOOLS.md#levels).

### Periodic audits run by hand, never in the gate

- [Tool inventory](../../scripts/review/TOOLS.md#periodic-audits).
- Prove a live configuration in seconds first: paths, ports, mode flags, one short request. A misconfiguration must fail immediately.
- Slow live tests run in a staying-open console. Wait for the user before another.
- GPU metrics are sampled lower bounds. Missing PIDs or counters are not zero.
- Performance runners use `BenchmarkLifecycle`, separating setup/load/warmup/cleanup and ranking only completed resident requests. Owner: [benchmark contract](../../scripts/benchmarks/README.md).

## Review

- Answer the ten [review questions](../skills/custom/review-questions/SKILL.md) against the change. they are this section's checklist.
- Read the latest [checkpoint](../../notes/REVIEWS.md). Focus on changed contracts.
- Trace startup, readiness, requests, cleanup and process ownership. Check error propagation.
- Check component keys, directory roles/types and config prefixes against [folder rules](FOLDERS.md). Judge sparse-folder audit findings by ownership.
- Report findings, checks run and remaining limits.
