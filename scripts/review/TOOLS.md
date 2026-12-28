# Code validation tooling

What runs today.

## Levels

Measured on this machine. The periodic, live and measure levels can open a model or service. When to run which
is [checks policy](../../.agents/rules/CHECKS.md) .

| Level | Scope | Typical time |
| --- | --- | --- |
| edit | staged-file hooks: ruff, codespell, ASCII punctuation | seconds |
| module | one `scripts.review.*` check: docs, layout, wiring, typography, model references | under 2 s |
| fast | no separate level. See `--commit`, which defers the slow sections | about 5 s |
| gate | `python -m scripts.review --commit` or `--push` `--yes` is denied by `consent.YES_BLOCKED`, and sections log to `runs/shared-state/logs/shared/review/` | see `gate_times` |
| suite | `python -m scripts.tests.run --commit` or `--push`, model-free | about 50 s total |
| periodic | slow audits run by hand on a cadence, never in the commit or push hooks (see Periodic audits) | minutes, sometimes a model |
| live | `bat/windows/checks/test_live_launchers.bat`, `test_live_backends.bat` | minutes |
| measure | a benchmark runner | minutes to hours |

## Periodic audits

Informational audits that never join the commit or push gate. Their findings are a review list, not a verdict.

- `bat/windows/checks/review_code_similarity.bat`: semantic duplicate pairs across Python sources. Needs the embedding model.
- `bat/windows/checks/review_document_similarity.bat`: semantic duplicate pairs across Markdown.
- `bat/windows/checks/review_codecharta.bat`: regenerates the CodeCharta architecture map.
- `bat/windows/checks/review_refresh_capability_matrix.bat`: regenerates the capability matrix reference view from run evidence.
- `python -m scripts.benchmarks.audit_timing`: benchmark timing-contract inventory, printed rather than gated.

### python -m scripts.review.tools.engineering_balance

- `python -m scripts.review.tools.engineering_balance`: over/under-engineering candidates with pros and cons.
- `python -m scripts.review.audit.windows.external_assets`: external paths.
- `scripts.review.tools`: atomic_writes, payload_boundaries, wrapper_audit.

Not periodic: jscpd duplicates, test duplicates, test coupling, uncited numbers and the general-specific and
specific-regression audits stay gated because each is a fast scan. Handoff bundles and
server-args reports are on-demand actions.

## Entry points

| Command | Covers |
| --- | --- |
| `python -m scripts.review --commit` | hook stage: layout, docs, model references, model sync, front-end wiring, private data, lint, formatting, spelling, deptry, lock and leftovers. `types` defers to push. Periodic full-push sections: [checks](../../.agents/rules/CHECKS.md#full-gate-and-suite) |
| `python -m scripts.review.tools.commit_hooks` | grouped git hooks |
| ... `--push` | hook stage: scoped checks over the unpushed range on every push, reusing commit greens. The whole-tree run also runs when due |
| `... --prune` | installed packages nothing imports or declares, with the uninstall command |
| `scripts/review/windows/check_repo.bat` | the full push-stage gate from a normal terminal |
| `scripts/review/windows/format_py.bat` | applies `ruff format` |
| `python -m scripts.tests.run --commit` / `--push` | regression suite through pytest, timings and reports. Scoped at commit, every class on the due pre-push run |
| `python -m scripts.tests.validate` | frameworks, gate, suite and live suites in one bar `--models` adds the source check |
| `python -m scripts.tools.stage_runner MODULE [ARGS...]` | wraps one long command in the same bar `--stage-known KEY` takes the range from `stage_times` |
| ... with `AI_MODEL_CHECKS=1` | adds asset/model checks kept out of regressions |
| `pre-commit run --all-files` | ruff lint and format, codespell |
| the overlay's `data/local_overlay/tools/private_audit.py` | the tree screen the gate runs, run directly |
| `python -m scripts.review.registries.jscpd_report` | jscpd verbatim duplicate blocks, with no baseline accepted. Needs `frameworks/benchmarks/jscpd` |
| `python -m scripts.review.checks.workbench.typescript` | `bun check` over `tsconfig.json`, `bun lint` and TypeScript practice rules. Needs Bun and Pi types |
| `python -m scripts.review.checks.similarity --code` | semantic duplicate pairs. Needs the model |
| `python -m scripts.benchmarks.audit_timing` | benchmark timing-contract inventory (printed, not gated) |
| `python -m coverage run -m scripts.tests.run --commit` | line coverage on the commit scope, then `coverage report` |

## uv tools

Isolated venvs under `runs/state/tools/uv/tools`.

| Tool | Version | Status |
| --- | --- | --- |
| codebase-memory-mcp | v0.12.1 | daily, [code search](../../.agents/rules/CODE-SEARCH.md) |
| graphifyy | v0.9.112 | daily, [code search](../../.agents/rules/CODE-SEARCH.md) |
| open-webui | v0.14.3 | trial, workbench link |

Install/remove: `uv tool install/uninstall <name>`. Updates: `update_frameworks --only tools`.

## Owners

| Tool | Covers |
| --- | --- |
| ruff lint | `[tool.ruff.lint]`: `E4 E7 E9 F UP C4 SIM I S C90 PT RET N RUF100`, line length 120, py313 |
| ruff format | `[tool.ruff.format]`. Generated `ids.py` excluded |
| `bun fmt` | JS/TS formatting, 120 columns, single quotes |
| basedpyright | type errors, `--level error`, no strict mode |
| `typescript.py` | Bun `check` and `lint` over maintained JS/TS, and TypeScript cast/`any`/`console.log` rules |
| pytest | regression execution, timings, failure details |
| `layout.py` | component keys, ownership, install roots, folder naming, batch references |
| `docs.py` | doc roles, budgets, links, anchors, model names |
| `model_references.py` | catalog ids, workflow defaults/filenames, quality references, AudioCpp runtime ids/paths |
| `model_sync.py` | installed models and duplicates |
| [frontend wiring](FRONTEND-WIRING.md) | asset targets resolve, DOM ids exist, settings keys both emitted and provided |
| `inventory_code.py` | inventory, file/function size, inline suppressions `--complexity-debt` regenerates `registries/GENERATED-COMPLEXITY-DEBT.md` |
| the overlay's private audit | personal names, private addresses, secrets and large files. Absent on a clone with no overlay, so the gate reports a skip rather than a pass |
| `dynamic_imports.py` | static imports. Five loaders exempt |
| `audit_timing.py` | which benchmark runners use the shared timing contract |
| `package_audit.py` | leftovers no import or manifest declares `--prune [--remove]` `uv lock --check` |
| `coverage.py`, `pip-audit` | coverage. Advisories in the gate (unreachable feed warns) |

Both ruff modes cover the repository root (`*.py`, `*.pyi`), excluding generated and ignored trees.
Codespell reads tracked Python and Markdown. Lint gates at the [McCabe limit](../../.agents/rules/CODE.md).
debt sits in `registries/GENERATED-COMPLEXITY-DEBT.md`. `S101` is ignored under `scripts/tests`.
`S603/S606/S607/S310` repo-wide because known local executables and curated URLs are intended.

## Deliberately absent

- Mutation testing.
- Standalone `bandit`/`semgrep`. ruff `S` covers the common cases.
- Markdown formatting `docs.py` enforces links, budgets, anchors and hygiene, and the doc tables are generated.
- Import-boundary linting. Layering is convention.
- Unchecked JS/TS modules and a CI server. Everything runs locally.
