# Feature-implementation benchmark

- One local model, one feature removed from a disposable copy, rebuilt from what the copy leaves
  behind.
- The sibling of [bug hunt](../bug_hunt/README.md): bug hunt injects a defect and grades a hidden
  check.
- This removes a whole feature and grades how many of its tests pass and whether a broader hidden
  check holds.
- Both run on the shared [exercise](../exercise/) machinery (sandbox, agent guard, grading).

```sh
uv run --no-sync python -m scripts.benchmarks.feature_impl.runner --list
uv run --no-sync python -m scripts.benchmarks.feature_impl.runner --case speech-rate --mode code-only --prepare-only --allow-dirty
uv run --no-sync python -m scripts.benchmarks.feature_impl.runner --case speech-rate --mode tests-removed --base-url http://127.0.0.1:18501/v1 --model qwen4-35b-a3b --yes
```

`--base-url` points at an already running OpenAI-compatible server. The runner starts and stops nothing.
`--context-window` defaults to `contexts.REPO_WORK` (128K) and refuses a lower value, as in bug hunt.

## The two modes

- `code-only`: only the implementation leaves the copy. The feature's tests stay, fail, and are the
  specification the model works against. Grading runs those visible tests.
- `tests-removed`: the tests leave too. The prompt carries a written specification instead, and the
  tests are restored into the copy only after the agent stops, purely for grading.

- Each run's evidence (`artifacts/summary.json`) records the mode, elapsed seconds, and the hidden
  check result.
- It also records the test counts (`run`, `passed` , `failed` , `errors` , `skipped` from the pytest
  junit report), and the paths the agent changed.
- The changed files are preserved under `artifacts/changed/` .
- The pass counts are the score.
- Implementation quality beyond them is judged from that preserved diff, not by a second model.

## Cases

`cases.py` covers one `FeatureCase` per task. It names the exact implementation block to remove and the exact
test block to remove in `tests-removed` mode. It also names the written specification, a probe/check script
that passes on the original and fails on the removal, and the test paths grading runs.

- To add a case, choose a model-free feature with a small, exact implementation block and tests
  that exercise it without native work.
- Prove both directions before adding it: the check passes on the original and fails with the block
  removed.
- Keep the check broader than the visible tests (malformed inputs, boundary values, mutation
  safety) so a narrow reimplementation cannot game it.
