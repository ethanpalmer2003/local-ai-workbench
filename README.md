# AI workspace

> Status: public for visibility only. This repository is not published for external use: no support,
> compatibility promise or stable interface. Expect breaking changes.

A workbench for testing local AI frameworks across environments and factors: operating systems (Windows
and Linux among them), GPUs and runtimes, build variants, quantization, context and offload settings,
and batch size, with installation, weights, configuration, launching and recorded evidence kept per
engine. It serves two jobs: comparing frameworks that offer similar capabilities, and tuning one
framework for a given device and memory budget.

## Workbench

[bat/browser/launch_workbench.bat](bat/browser/launch_workbench.bat) opens a read-only local dashboard for
services, catalog models, GPU state, recent runs and logs. The existing speech test page is embedded as its
Speech tab. [Guide](scripts/launchers/workbench/README.md).

## What the workspace adds

Each framework is third-party and keeps its own configuration, ports and weight paths. Four conventions
make them comparable:

- One canonical key per component, used across configuration, catalogs, tests and batches.
- Readiness checks with the same meaning for every engine.
- Provenance stored beside each measurement.
- Results whose inputs changed are marked stale rather than compared.

## Comparing and tuning

Frameworks are measured alone and in combined workflows that replicate real use: a language model with
speech and recognition behind one gateway, or a quantized model with a tuned inference engine and an
agent harness. A workflow states what a stack must provide, and a stack that cannot meet it is refused at
launch. Similar functions are compared across engines. The comparable set, its weights and its workflows
are the ones configured in the repository, for example the [model catalog](scripts/config/models/catalog.json).

Tuning keeps the workload fixed and changes one variable for the machine under test: the GPU runtime and build
variant, context and offload settings, quantization and batch size. The engines, runtimes and builds
tuned here are the configured ones, for example the [component configuration](scripts/config/project_config.py)
a component's own guide carries its settings. Both jobs follow the same evidence rule.

## Evidence

A long run records the workspace and framework commits, the digest of the script that produced it,
weight identity, effective settings, corpus revision and manifest hash. Recognition is scored with word
and character error rates against a pinned multilingual corpus, whose languages and clips are recorded
with its manifest. Synthesized speech is checked against the requested text. Methods are in
[scripts/benchmarks/README.md](scripts/benchmarks/README.md).

## In progress

Pending work lives in five places, registered in [work_queues.py](scripts/review/lists/work_queues.py):

- [TODO](notes/TODO.md): decided local work awaiting its turn.
- [Deferred](scripts/config/shared/deferred.yaml): parked things, joined by subject, each with its cause and
  what would unpark it.
- [Inference engines](scripts/config/shared/inference_engines.yaml): where each inference engine stands here.
- [Upstream](notes/UPSTREAM-INDEX.md): upstream symptoms and the local response.
- [Failure modes](.agents/FAILURES.md): process failures and their guards.

## Layout

Launchers are in [bat/](bat). Code, configuration and setup in [scripts/](scripts/README.md). Notes in
[notes/](notes/). Working rules in [AGENTS.md](AGENTS.md), indexed by the [working rules index](.agents/README.md)
host configuration overlays and tool policies in [harness/](harness/README.md). The `data/`,
`frameworks/` and `trash/` folders are not tracked by Git. See [onboarding](notes/ONBOARDING.md) to
recreate the installations.
