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
- `python -m scripts.review.audit.generalization_audit` for check and audit rules that name one concrete path or module.

## Entry points

| Command | Covers |
| --- | --- |
| `python -m scripts.review.tools.commit_hooks` | grouped git hooks |
| `python -m scripts.review --commit` | commit-scoped content gate |
| `python -m scripts.tests.run --commit` | commit-scoped model-free suite |
| `bat/windows/checks/check_repo.bat` | full push-stage gate from a terminal |
| `bat/windows/checks/format_py.bat` | applies `ruff format` |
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

## Duplicate screen

`python -m scripts.review.checks.similarity` is opt-in and needs a model. It starts the cataloged embedding
model, embeds every bullet and sentence in the maintained Markdown, and pairs registry sections that share at
least two units (or one of 25+ words). This mode reads Markdown only, which is why its batch is
[review_document_similarity.bat](../../bat/windows/checks/review_document_similarity.bat) . Python sources are
the `--code` mode below, run by
[review_code_similarity.bat](../../bat/windows/checks/review_code_similarity.bat) .

- Findings are pairs to review.
- The check never edits a document.
- `--threshold` , `--top` and `--strict` tune it, and `--no-server` reuses a running server.
- Tables, code fences and procedural lines are excluded.
- Each run writes `runs/shared-state/generated/shared/similarity/<mode>/<run>/report.json` , which
  dates it and records a content digest per file.

## The next run then

- The next run then says how many files changed since it.
- Those folders are prunable.
- A page that quotes a pair count names the date and build it came from, since counts move as the
  tree changes.

Batches: [review_document_similarity.bat](../../bat/windows/checks/review_document_similarity.bat) ,
[review_code_similarity.bat](../../bat/windows/checks/review_code_similarity.bat) .

- `--code` switches to functions: one chunk per function or method (AST, bodies of 3+ lines), tests
  skipped, threshold 0.95, every pair reported.
- Code duplicates are weaker evidence, so read them as a list rather than a defect count.
- It is part of the [repository review](README.md).
- Renamed structural copies and same-verb writers for one private store fail the deterministic
  [one-way audit](tools/one_way.py).
- This embedding check remains for semantic duplicates whose structure differs.

- Floors, measured on 2026-11-16 over 303 files and 1,753 functions: the shipped floor reports 3
  pairs.
- Dropping to 2 lines and 40 characters reports 31, still a reviewable list, which is what brings a
  renamed copy into view.
- A verbatim matcher does not: pylint's `duplicate-code` found 45 blocks here.
- It missed a copied flag-stripping idiom outright once one identifier was renamed, so the semantic
  check sees a rule re-implemented rather than pasted.
