# Bug-hunt benchmark

One local model, one injected defect, one hidden repair check. The runner copies the tracked tree to
a disposable directory. It applies an exact source edit and captures the failure. It gives the model
only that failure. It grades the result with a check the model never sees. Deleting the copy is the revert.

The sandbox, agent run and grading machinery is shared with
[feature implementation](../feature_impl/README.md) in [exercise](../exercise/sandbox.py) . This folder covers
only the defect catalog and its CLI.

```sh
uv run --no-sync python -m src.benchmarks.bug_hunt.runner --list
uv run --no-sync python -m src.benchmarks.bug_hunt.runner --bug staleness-large --prepare-only --allow-dirty
uv run --no-sync python -m src.benchmarks.bug_hunt.runner --bug staleness-large --base-url http://127.0.0.1:8091/v1 --model qwen4-35b-a3b --yes
```

`--base-url` names an already running OpenAI-compatible server. The runner does not start or stop a model.
Pass `--api-key` when the server requires one. `--timeout` is the agent budget in seconds (900 by default),
and long runs need approval first ([AGENTS.md](../../../.agents/AGENTS.md)). `--prepare-only` builds and reproduces
without an endpoint and keeps the copy for inspection. `--keep-sandbox` keeps the copy after grading.

- Bug hunt is whole-repo work, not a toy-file check.
- `--context-window` defaults to `contexts.REPO_WORK` (128K) in
  [contexts](../../config/shared/contexts.py) and refuses a lower value.
- The runner asks `/v1/models` what the endpoint serves, stops when a reported context is below
  that, and warns when the answer is unknown.
- Pass a larger `--context-window` when the server serves more.
- The effective value is the smaller of the two.

## On llama.cpp, qwen4 is

- On llama.cpp, `qwen4` is the matching profile and defaults to `REPO_WORK` (128K)
  ([tuning](../../config/llamacpp/TUNING.md)).

## What the model sees

- The copy holds every tracked file except the two notes review pages and this harness.
- The model gets the code and the documentation, but not the review records or the defect
  implementer.
- Git metadata is deliberately absent.
- Pi's tool policy refuses `git`, network commands and paths outside the copy.
- The prompt contains the exception line, not the repro source, and no hidden check.

- The copy is a tidy sandbox, not a security boundary.
- Pi and its Python run as the current user on Windows or Linux, so a model that deliberately explores the host
  can still read the real checkout.
- For a hard boundary, run the agent under a dedicated Windows user whose NTFS permissions deny the
  real tree, or under a dedicated Linux user with read access denied. A VM is the other option.
- The copy and its state live under the system temp directory, not under this repository, so `git`
  cannot walk upward into the real checkout.

## Bugs

`bugs.py` covers one `Bug` record per task:

- `path`: the file to edit.
- `old` and `new`: the exact anchor and its replacement. The runner refuses anything but one match.
- `repro`: a short Python script that must fail in the copy.
- `check`: a short Python script that must pass after a correct repair.
- `summary`: one line for `--list`.

- Three demos form a difficulty ladder.
- `staleness-size` (low) hashes file size instead of file bytes, so every same-length edit is
  invisible.
- `staleness-large` (medium) reads files under 4 KiB but hashes only the size of larger ones.
- The small-file tests still pass and only a large same-length edit fails.
- It is the default, and Pi on Strata Qwen4 solved it in 58.2 s on 2026-12-10.

- `lifecycle-poison` (hard) marks a stage resident before its model load runs, so a failed first
  load is never retried.
- Later requests run against a model that never loaded.
- The existing suite passes on all three, the repro fails with `AssertionError` , and all are pure
  Python.
- They are fast and unrelated to the coding-LLM stack, so the heavy model keeps the machine.
- A 58-second solve on the medium rung is the current calibration point.

### Timing the hard rung

- Timing the hard rung against it gauges headroom.

To add a bug, choose a model-free behavior with a natural failure. Write the repro and the check.
Prove both directions before adding it: the repro fails with `old` and passes with `new`. The check passes with `new` and
fails with `old`. Keep the check broader than the repro so a narrow patch cannot game it.

## Evidence

Each run writes `logs/agent.log`, `artifacts/error.txt`, `artifacts/repro.log`, `artifacts/check.log`,
`artifacts/summary.json`, and the changed files under `artifacts/changed/`. The report records the source commit,
endpoint, model, timeout, elapsed time and whether the check passed. A timed-out run is graded like any other,
so an unfinished repair is a failure rather than a missing row.

The real checkout is checked for a clean tree before a prepared run. `--allow-dirty` exists only for developing a
bug spec. A published result should name a commit and use a clean tree.
