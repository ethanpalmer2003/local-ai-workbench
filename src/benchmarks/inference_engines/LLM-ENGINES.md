# LLM inference engine retesting

Status, membership, support fields and evidence live in
[inference_engines.yaml](../../config/shared/inference_engines.yaml) and render in
[GENERATED-LLM-ENGINES.md](GENERATED-LLM-ENGINES.md). Evidence rungs are in
[GENERATED-EVIDENCE-LADDER.md](GENERATED-EVIDENCE-LADDER.md).

## Retesting

- Retest membership comes from [retest_llm_engines.py](retest_llm_engines.py) and its
  [broken](../../../scripts/windows/benchmarks/retest_broken_llm_engines.bat) and
  [working](../../../scripts/windows/benchmarks/retest_working_llm_engines.bat) wrappers.
- Both write under `data/benchmarks/inference_engines/retest/` using the row's prompt contract and
  weights.
- Serving a request is the next check. An engine row passes only when its probe names a live result.
- Blocked rows are not retested because nothing installs. A recheck reads the upstream install page for
  an artifact or GPU-tested result newer than `as_of`.
- A passing retest moves the row in `inference_engines.yaml` and regenerates the roster. An untested
  row moves on its first GPU run. behind, paused or blocked rows wait for their `revisit`.

## Owners

Update paths per row: [UPDATES.md](../../download/frameworks/UPDATES.md) and the YAML record itself.
Faults: [UPSTREAM-INDEX.md](../../../docs/UPSTREAM-INDEX.md). llama.cpp builds:
[BUILDS.md](../../config/llamacpp/BUILDS.md). Cross-engine comparisons:
[MODEL-COMPARISONS.md](../MODEL-COMPARISONS.md). Pending work: [TODO.md](../../../docs/TODO.md).
