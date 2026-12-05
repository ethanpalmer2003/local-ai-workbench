# Code validation tooling

What runs today.

## Levels

Measured on this machine; only the last two open a model or service. When to run which is [checks policy](../../.agents/CHECKS.md).

| Level | Scope | Typical time |
| --- | --- | --- |
| edit | staged-file hooks: ruff, codespell, ASCII punctuation | seconds |
| module | one `scripts.review.*` check: docs, layout, wiring, typography, model references | under 2 s |
| fast | `python -m scripts.review --commit --fast`: repo-wide, minus types, inventory, advisories and the package listing | about 5 s |
| gate | `python -m scripts.review --commit` or `--push`; `--yes` is denied by `consent.YES_BLOCKED`, and sections log to `runs/state/logs/shared/review/` | see `gate_times` |
| suite | `python -m scripts.tests.run --commit` or `--push`, model-free | about 50 s total |
| live | `bat/checks/test_live_launchers.bat`, `test_live_backends.bat` | minutes |
| measure | a benchmark runner | minutes to hours |
| publish | the overlay's own audit, `--history` and `--scrub` | seconds to a minute |

## Entry points

| Command | Covers |
| --- | --- |
| `python -m scripts.review --commit` | hook stage: layout, docs, model references, front-end wiring, private data, lint, formatting, spelling, advisories, deptry, lock and leftovers. `types`, `inventory` and `dead code` are deferred to push and named in the output |
| ... `--push` | the same over every unpushed change, including the three deferred sections |
| ... `--fast` | the same minus types, inventory, advisories and the package summary |
| `... --prune` | installed packages nothing imports or declares, with the uninstall command |
| `scripts/review/check_repo.bat` | the full push-stage gate from a normal terminal |
| `scripts/review/format_py.bat` | applies `ruff format` |
| `python -m scripts.tests.run --commit` / `--push` | regression suite through pytest, timings and reports; scoped at commit, every class at push |
| `python -m scripts.tests.validate` | frameworks, gate, suite and live suites in one bar; `--models` adds the source check |
| `python -m scripts.tools.stage_runner MODULE [ARGS...]` | wraps one long command in the same bar; `--stage-known KEY` takes the range from `stage_times` |
| ... with `AI_MODEL_CHECKS=1` | adds asset/model checks kept out of regressions |
| `pre-commit run --all-files` | ruff lint and format, codespell |
| `python -m scripts.review --scrub` | tree and history scan for private content, through the overlay; asks first, `--yes` when the user asked for it |
| the overlay's `tools/private_audit.py [--history]` | the same scan, run directly |
| `python -m scripts.review.checks.duplicates` | pylint verbatim blocks against the reviewed baseline |
| `python -m scripts.review.checks.similarity --code` | semantic duplicate pairs; needs the model |
| `python -m scripts.review --scrub` | tree and history scan for personal terms before publishing |
| `python -m scripts.benchmarks.audit_timing` | benchmark timing-contract inventory (printed, not gated) |
| `python -m coverage run -m scripts.tests.run --commit` | line coverage on the commit scope, then `coverage report` |

## Owners

| Tool | Owns |
| --- | --- |
| ruff lint | `[tool.ruff.lint]`: `E4 E7 E9 F UP C4 SIM I S C90 PT RET N RUF100`, line length 120, py313 |
| ruff format | `[tool.ruff.format]`; generated `ids.py` excluded |
| basedpyright | type errors, `--level error`, no strict mode |
| pytest | regression execution, timings, failure details |
| `layout.py` | component keys, ownership, install roots, folder naming, batch references |
| `docs.py` | doc roles, budgets, links, anchors, model names |
| `model_references.py` | catalog ids, workflow defaults, AudioCpp runtime ids/paths |
| [frontend wiring](FRONTEND-WIRING.md) | asset targets resolve, DOM ids exist, settings keys both emitted and provided |
| `inventory_code.py` | inventory, file/function size, inline suppressions; `--complexity-debt` regenerates `lists/GENERATED-COMPLEXITY-DEBT.md` |
| the overlay's private audit | personal names, private addresses, secrets and large files; absent on a clone with no overlay, so the gate reports a skip rather than a pass |
| `dynamic_imports.py` | static imports; five loaders exempt |
| `audit_timing.py` | which benchmark runners use the shared timing contract |
| `package_audit.py` | leftovers no import or manifest declares; `--prune [--remove]`; `uv lock --check` |
| `coverage.py`, `pip-audit` | coverage; advisories in the gate (unreachable feed warns) |

Both ruff modes cover the repository root, `*.py`/`*.pyi` only, excluding `.venv`, `frameworks`, `data`, `trash`, `state`, run outputs and `ids.py`. Codespell reads tracked Python and Markdown.

Lint gates at the [McCabe limit](../../.agents/CODE.md). Anything above it is listed in `lists/GENERATED-COMPLEXITY-DEBT.md` and has to be split; the ledger is the only place debt is recorded. The table is currently empty. `S101` is ignored under `scripts/tests`; `S603/S606/S607/S310` repo-wide because known local executables and curated URLs are intended.

## Deliberately absent

- Mutation testing.
- Dead-code and duplicate-code detectors: `inventory_code.py` covers function bodies only.
- Standalone `bandit`/`semgrep`; ruff `S` covers the common cases.
- Markdown formatting; `docs.py` enforces links, budgets, anchors and hygiene, and the doc tables are generated.
- Import-boundary linting; layering is convention.
- JS/TS tooling and a CI server; everything runs locally.
