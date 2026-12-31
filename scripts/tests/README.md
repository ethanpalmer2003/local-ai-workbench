# Tests

- Regression setup: [shared fixtures and adapter contracts](shared/FIXTURES.md).
- Sources/UI: `cases/<component>/`, `ui/<component>/`. Cross-component cases are grouped by purpose under [cases/shared](cases/shared/README.md), the gate's own cases under [cases/review](cases/review/README.md), the modules behind the run commands under [cases/suites](cases/suites/README.md), and new smoke tests in their own `cases/smoke/` folder.
- [Generated test index](GENERATED-TESTS.md) lists every case area with its test count and guide. The [generated batch index](../../bat/GENERATED-BATCHES.md) lists the batches that start a run.
- `registry.py` finds every `test_*.py` class by parsing the file and imports its module by path.
  It also names the suite classes that live beside their workers (including
  `frameworks_smoke.DEFAULT_CLASSES`). `run.py` hands pytest node ids for those classes. A test file needs no registry edit. A class added to a non-test module must be named. Ad-hoc run: `pytest scripts/tests/cases/<area> -q`.
- The default run is a feedback loop ([selection](scoped_selection.py) covers the rule): it keeps
  the direct users and tests of changed symbols, and the import walk for structural changes. Every push runs the scoped suite over its range,
  reusing classes green at commit, and on the periodic full push the pre-push hook also runs every
  class.

## Explicit --all --push reuses

- Explicit `--all --push` reuses green commit stamps and drops only classes a later commit reaches.
  A clean tree runs none. A branch without upstream keeps every class. A change with no Python
  module, or a comment or docstring edit, runs none.
- The graph reads every Python file under `scripts/` that git lists. `FULL_TRIGGERS` in [scoped_selection.py](scoped_selection.py) is empty by default. Changes to `registry.py`, `run.py` or `scoped_selection.py` force the manifest and selector test modules instead of every class. Add paths to `FULL_TRIGGERS` to restore the all-class trigger. `AI_CONSENT=1` confirms a full run unattended.
- `--terminal` or `AI_VISIBLE_TERMINAL=1` relaunches the suite, validation, live suites and gate in a visible console with progress.
- Regression execution is pytest. The artifacts keep their existing shape (`report.md`,
  `timings.json`, `unittest.txt`), and `summary.json` adds the counts, elapsed time and paths the
  closing `[SUITE]` line echoes.
- Model and install checks (what a GGUF, catalog entry or installed framework declares) sit behind
  `requires_model_check`: skipped by default, run with `AI_MODEL_CHECKS=1`. The criterion is what a
  check asserts, never how long it takes. Only a download, framework update or machine change can
  break them. Behavior this repository covers stays in the default suite.

## pytest-timeout gives every test

- `pytest-timeout` gives every test a [60-second deadline](../../pyproject.toml), so a hung probe or
  socket fails that test. Skipped tests and reasons are written to `artifacts/unittest.txt`. The
  closing summary groups skipped tests by reason, with the count and owning case categories.
- New test output mirrors source through `CasePaths`, and the first folder under `cases/` decides
  the lifetime. Probes write under `runs/tests/probes/<case>/<outcome>/<YYYY-MM-DD>/<run>/{logs,artifacts,temp}`
  and their evidence is permanent, because a live native check is expensive to repeat and its last
  result is the record.
- Every other category writes under
  `runs/temp/test-runs/<category>/<case>/<outcome>/<YYYY-MM-DD>/<run>/...`. The writer keeps the
  newest three per case, and `state_cleanup --temp` removes every temp entry older than 7 days on
  commit.
- To make a test retained, move it under `cases/probes/`. To make it temp, move it out.
  Media-generation areas nest under `media_inputs/`. Engines shared by speech practice stay at the
  root. Historical results stay at their original paths.
- Performance runners and new results live in [`scripts/benchmarks`](../benchmarks/README.md).

## Native suites and their

- Native suites and their arms are documented beside their modules under [cases/suites](cases/suites/README.md): launchers own user-facing start/stop, ports and proxy wiring, backends own direct engine and model probes. Both suites skip when sources, installed models and frameworks are unchanged since their last pass, refuse an occupied port instead of stopping a session, and write the same `results.json`/`report.json` shape.
- Execution rules, evidence conventions and report/status categories are documented in [EXECUTION-AND-REPORTING.md](EXECUTION-AND-REPORTING.md).
