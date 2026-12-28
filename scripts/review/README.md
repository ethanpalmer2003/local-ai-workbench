# Repository review

- Run the review through git hooks. Pre-commit runs the scoped content gate. Every push runs the scoped gate and suite over its range, reusing commit greens.
- When `scripts/tools/push_schedule.py` says the full run is due, pre-push also runs the whole-tree gate and suite.
- `scripts/review/windows/check_repo.bat` runs the full push-stage gate by hand. `python -m scripts.review --local` runs both machine groups, and `--all` runs both gates.
- `--yes` stays refused by `consent.YES_BLOCKED`. `--summary` prints one line per section.
- Reports go to `runs/shared-state/generated/shared/code_review/<run>/`.

## Checks and tools

- [GENERATED-CHECKS.md](registries/GENERATED-CHECKS.md) lists the repository checks. [GENERATED-REPORTERS.md](registries/GENERATED-REPORTERS.md) lists reporters.
- [GENERATED-COMPLEXITY-DEBT.md](registries/GENERATED-COMPLEXITY-DEBT.md) lists suppressed McCabe debt.
- [EXAMPLES.md](EXAMPLES.md) gives one mistake per check, its printed line and the fix.
- [TOOLS.md](TOOLS.md) covers levels, commands and owners. [LIBRARIES.md](LIBRARIES.md) covers tool boundaries.
- [HANDOFF.md](HANDOFF.md) covers handoff bundles. [PORTABILITY.md](PORTABILITY.md) covers another repository.
### Policy and exceptions

- [PSTACK.md](PSTACK.md) records ported rules. [SIMILARITY.md](SIMILARITY.md) covers the optional duplicate screen.
- [checks policy](../../.agents/rules/CHECKS.md) defines scopes, levels and consent. [Markdown rules](../../.agents/rules/NOTES-CONVENTIONS.md) define documents.
- `python -m scripts.review.registries.exceptions` gates exception families against `registries/approved-exceptions.json`. New exceptions need user approval.

## Front-end wiring

- `checks/workbench/frontend_wiring.py` runs static literal checks through `frontend_core.py`. It never executes pages.
- Asset references and DOM ids must resolve. Settings reads must match launcher output and test fixtures.
- Workbench UI fetches backend-owned values, routes and API paths from `/api/ui` and `/api/runs`.

## Fixing and finding

- `ruff check --fix` and `ruff format` apply in pre-commit. Other sections report findings for the reader.
- `checks/docs.py --words` prints word counts and budgets. `--roles` counts roles, and `--links` reports pointers and unlinked documents.
- A link fails when it is absolute, uses a backslash, points into an untracked path, or misses its target.
### Rule checks

- `checks/style/semicolons.py` fails prose semicolons. `checks/prose/unslop.py` rejects deterministic AI prose tells.
- `checks/prose/technical_writing.py` checks headings, clipped forms and vague effort or speed words.
- `checks/style/type_casts.py` rejects `typing.cast` outside tests. `checks/style/json_boundaries.py` rejects parsed JSON reads before an `isinstance` check.
### Repository checks

- [json_values.py](../shared/io/json_values.py) holds runtime validators for new JSON boundary code.
- `checks/workbench/typescript.py` runs Bun check and lint plus TypeScript practice rules.
- `audit/specific_regressions.py` rejects tests pinning a concrete path or identity literal. `audit/duplicate_tests.py` rejects repeated test blocks.
- `checks/message_durability.py` rejects stale blocker references and restated push windows.
- `audit/visibility_audit.py` checks function visibility against cross-module callers. `tools/one_way.py` rejects structural copies and same-verb writers.

### Optional tools

- Optional tools such as `engineering_balance`, `atomic_writes`, `payload_boundaries` and `wrapper_audit` report candidates. The reader decides.

## Scope

- The commit gate checks touched sections. The push gate checks scoped sections plus pushed-only audits such as types, taxonomy, cohesion, hardcoded paths and option sprawl.
- The periodic full push adds whole-tree audits: dead code, inventory, one way, output, prose economy and visibility.
- Machine state checks run at push. Local data audits report and prune instead of blocking.
- Framework validation belongs beside its component: startup checks in `config/<component>/`, offline cases in `tests/cases/<component>/`, update checks in [UPDATES.md](../download/frameworks/UPDATES.md), and live preflight in `benchmarks/shared/preflight.py`.
