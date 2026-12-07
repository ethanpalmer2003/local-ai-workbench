# Checks

## Environment

- Interpreter `<repo>/.venv/Scripts/python.exe`. A restricted uv cache needs `UV_CACHE_DIR=<repo>/runs/state/cache/shared/uv`.
- Dependencies are declared in `pyproject.toml` and locked in `uv.lock`. CPU torch/torchaudio use the PyTorch CPU index.

## Commands

- `python -m scripts.review.checks.layout` checks structure `.docs` documents `.comments` rejects markers, banners and commented-out code `.expression` rejects a condition nesting operators three levels deep.
- `basedpyright --level error` catches type/name contracts. Syntax compilation alone is not enough. Run from `<repo>` with the project environment and a normal-token invocation, or dependency discovery reports false missing imports.
- `python -m scripts.review` runs only at a hook stage. Run one section (`python -m scripts.review.checks.<name>`) while iterating. `scripts/review/check_repo.bat` runs the full push-stage gate by hand.
- An import smoke check starts no suite, model, GPU or service.

## When

- A commit checks what it is recording: `--commit` reads the index against `HEAD`, so an unstaged edit cannot widen the set and earlier unpushed commits do not run again. The scoped gate and scoped suite follow ruff, codespell and the punctuation pass `types`, `inventory`, `dead code` and `advisories` defer to push, which runs every section anyway. About five seconds for a code change, seconds for prose.
- Both stages run fast to slow: lint, format, codespell and punctuation, then the gate, then the suite, and pre-commit stops at the first failing hook. Inside the gate the measured-slowest sections start first in parallel, so a green run costs one batch. A cheap failure does not cancel work already running. Medians: `python -m scripts.review.gate_times`.
- To collect every finding in one run, commit and push: the hooks run the full gate and suite and report every failing section. `python -m scripts.tests.validate --yes` runs the native and live stages through a failure and prints one summary. The hooks stay fail-fast.
- When the commit is meant to land straight away, `bat/land.bat -m "message"` (or `python -m scripts.tools.land -m "message"`) stages, commits with the commit-level gate and suite deferred, and pushes, so those two run once instead of twice. A registry or suite-file change still selects every class, which is why such a commit is closer to a minute than five seconds.
- A push checks everything: `--push` runs every section and every class when the unpushed commits touch Python, and the prose sections with no class when they do not. No Python behavior changed, and the last push was green.
- Full gate and suite runs ignore `--yes`. Only the hook stages select them. The deny list is `consent.YES_BLOCKED`, so removing an entry is the future switch that lets `--yes` unlock it. Single files and sections are exempt. There is no separate edit stage.
- The suite is a feedback loop: one import hop from the change. No Python path runs none. Comments and docstrings too, and the three manifest files ([registry](../scripts/tests/registry.py), runner, selection) keep every class.
- The gate is scoped the same way. The type check covers the changed modules plus their direct importers. `--commit` reads the index against `HEAD`, `--push` adds unpushed commits, and an empty set runs every section. `--fast` skips types, inventory, advisories and the package summary. Each section records its seconds under `runs/state/logs/shared/review/`.
- Staleness has one owner per question: which files to read and what moved since upstream is [file sets](../scripts/shared/file_sets.py), git only. Whether inputs still match a recorded run is [staleness](../scripts/shared/staleness.py), content only, backing the live-suite stamps and the validation cache. Evidence age is an age rule beside the evidence.
- Live and measure work is scheduled from [TODO](../notes/TODO.md), never part of a code change. Levels: [tool inventory](../scripts/review/TOOLS.md#levels).
- Prove a live configuration in seconds first: paths, ports, mode flags, one short request. A misconfiguration must fail immediately.
- Slow speech tests run in a console that stays open (`launch_module(..., mode=SPLIT_INDEPENDENT)`). Wait for the user before another.
- GPU metrics are sampled lower bounds. Missing PIDs or counters are not zero.
- Performance runners use `BenchmarkLifecycle`, separating setup/load/warmup/cleanup and ranking only completed resident requests. Owner: [benchmark contract](../scripts/benchmarks/README.md).

## Review

- Answer the ten [review questions](REVIEW.md) against the change. They are the checklist this section used to describe.
- Read the latest [checkpoint](../notes/reviews/README.md). Focus on changed contracts.
- Trace startup, readiness, requests, cleanup and process ownership. Check error propagation.
- Check component keys, directory roles/types and config prefixes against [folder rules](FOLDERS.md). Judge sparse-folder audit findings by ownership.
- Report findings, checks run and remaining limits.
