# Code review status

- Index only: current contracts, one line each, with the owner that carries the detail.
- Dated trial records are not kept here.
- Undecided tries live in [TODO](TODO.md), settled decisions in
  [resolved questions](OPEN-QUESTIONS-RESOLVED.md), run evidence in
  [test status](../scripts/tests/notes/STATUS-INDEX.md).
- Reviews already acted on are marked by their outcome: a guarded row in
  [FAILURES](../.agents/skills/custom/failure-modes/SKILL.md), a settled question, or the commit
  that landed them.
- They are never kept here as open findings.

| Area | Current state |
| --- | --- |
| Structure | Canonical component keys cover model, install, config, launcher, test and batch paths. `project_config.component()` covers paths and native-layout exceptions. [Folder rules](../.agents/rules/FOLDERS.md) define the contract. The layout and docs checks enforce it. |
| Benchmarks | The shared lifecycle separates startup, loading, warmup, requests and cleanup. The ASR coverage ledger exposes unsupported, manual and pending adapters. [Benchmarks](../scripts/benchmarks/README.md) covers the method. |
| Runtime | Shared owners cover process readiness and cleanup, audio preparation, multipart uploads and native-library binding. [Runtime guide](../scripts/launchers/shared/README.md) covers usage. |
| Regressions | Shared process, HTTP, media and startup fixtures own reusable setup. Live inference stays explicit. [Fixture guide](../scripts/tests/shared/FIXTURES.md) covers usage. |
| Default stack | The local coding default and its justification, generated from [default_stack.yaml](../scripts/config/shared/default_stack.yaml): [generated page](GENERATED-DEFAULT-STACK.md). |

Validation evidence belongs in [test status](../scripts/tests/notes/STATUS-INDEX.md).
[TODO](TODO.md) covers pending work. [Review practice](../.agents/rules/CHECKS.md#review) covers review
practice. Keep this page current-state only.
