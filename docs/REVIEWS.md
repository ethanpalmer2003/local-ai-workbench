# Code review status

- Index only: current contracts, one line each, with the owner that carries the detail.
- Dated trial records are not kept here.
- Undecided tries live in [TODO](TODO.md), settled decisions in
  [resolved questions](OPEN-QUESTIONS-RESOLVED.md), run evidence in the
  [capability matrix](../src/tests/notes/GENERATED-CAPABILITY-MATRIX.md).
- Reviews already acted on are marked by their outcome: a guarded row in
  [FAILURES](../.agents/skills/custom/failure-modes/SKILL.md), a settled question, or the commit
  that landed them.
- They are never kept here as open findings.

| Area | Current state |
| --- | --- |
| Structure | Canonical component keys cover model, install, config, launcher, test and batch paths. `project_config.component()` covers paths and native-layout exceptions. [Folder rules](../.agents/rules/FOLDERS.md) define the contract. The layout and docs checks enforce it. |
| Benchmarks | The shared lifecycle separates startup, loading, warmup, requests and cleanup. The ASR coverage ledger exposes unsupported, manual and pending adapters. [Benchmarks](../src/benchmarks/README.md) covers the method. |
| Runtime | Shared owners cover process readiness and cleanup, audio preparation, multipart uploads and native-library binding. [Runtime guide](../src/launchers/shared/README.md) covers usage. |
| Regressions | Shared process, HTTP, media and startup fixtures own reusable setup. Live inference stays explicit. [Fixture guide](../src/tests/shared/FIXTURES.md) covers usage. |
| Default stack | The local coding default and its justification, generated from the `default_stack` section of [inference_engines.yaml](../src/config/shared/inference_engines.yaml): [generated page](GENERATED-DEFAULT-STACK.md). |

Validation evidence belongs in the [capability matrix](../src/tests/notes/GENERATED-CAPABILITY-MATRIX.md).
[TODO](TODO.md) covers pending work. [Review practice](../.agents/rules/CHECKS.md#review) covers review
practice. Keep this page current-state only.
