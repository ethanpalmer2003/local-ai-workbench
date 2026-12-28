# Code validation tooling

- When to run which level: [checks policy](../../.agents/rules/CHECKS.md).
- What each repository check catches: [EXAMPLES.md](EXAMPLES.md) and [GENERATED-CHECKS.md](registries/GENERATED-CHECKS.md).
- Tool ownership and boundaries: [LIBRARIES.md](LIBRARIES.md).

## Levels

| Level | Scope | Typical time |
| --- | --- | --- |
| edit | staged-file hooks: ruff, codespell, punctuation | seconds |
| module | one `scripts.review.checks` module while iterating | under 2 s |
| commit | `python -m scripts.review --commit` and `python -m scripts.tests.run --commit` | about 30 s |
| push | scoped gate and suite over the unpushed range, plus due full run | minutes when full |
| live or measure | `bat/windows/checks/test_live_launchers.bat`, `test_live_backends.bat`, benchmarks | opt-in |

## Periodic audits

Informational audits run by hand and never join hooks:

- `bat/windows/checks/review_code_similarity.bat` for semantic Python duplicate pairs. It needs the embedding model.
- `bat/windows/checks/review_document_similarity.bat` for semantic Markdown duplicate pairs.
- `bat/windows/checks/review_codecharta.bat` for the CodeCharta architecture map.
- `bat/windows/checks/review_refresh_capability_matrix.bat` for the capability matrix reference view.
- `python -m scripts.benchmarks.audit_timing` for benchmark timing coverage.

### Engineering candidates
- `python -m scripts.review.tools.engineering_balance` for over- and under-engineering candidates.

## Entry points

| Command | Covers |
| --- | --- |
| `python -m scripts.review.tools.commit_hooks` | grouped git hooks |
| `python -m scripts.review --commit` | commit-scoped content gate |
| `python -m scripts.tests.run --commit` | commit-scoped model-free suite |
| `scripts/review/windows/check_repo.bat` | full push-stage gate from a terminal |
| `scripts/review/windows/format_py.bat` | applies `ruff format` |
| `python -m scripts.tests.validate` | frameworks, gate, suite and live suites in one bar |
| `python -m scripts.tools.stage_runner MODULE [ARGS...]` | one long command with progress and timing |
| `python -m scripts.review.checks.similarity --code` | optional semantic duplicate pairs |
| `python -m scripts.review.checks.workbench.typescript` | Bun check and lint plus TypeScript practice rules |
| `python -m scripts.benchmarks.audit_timing` | benchmark timing-contract inventory |

## Owners

### Toolchain

- `ruff lint` and `ruff format` handle lint and formatting. JS and TS formatting runs through Bun.
- `basedpyright` checks types at error level. `pytest` runs the model-free suite.

### Repository checks

- `layout.py` checks component keys, ownership, install roots, folder naming and batch references.
- `docs.py` checks roles, budgets, links, anchors, root navigation, model names and generated page headers.
- `model_references.py` checks catalog and workflow references. `model_sync.py` checks installs and duplicates.
- `frontend_wiring.py` checks asset targets, DOM ids, settings keys and Workbench backend ownership.
- `inventory_code.py` checks structure, file size and function size. `--complexity-debt` regenerates its page.

### Reports

- `dynamic_imports.py` checks static import boundaries. `package_audit.py` checks imports and lock state.
- `coverage.py` and `pip-audit` report coverage and advisories.

## Deliberately absent

- Mutation testing and standalone `bandit` or `semgrep`, because ruff `S` covers common cases.
- Markdown formatting, because `docs.py` enforces structure, links and budgets.
- Import-boundary linting, unchecked JS or TS modules, and a CI server.
