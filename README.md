# AI workspace

> Public for visibility only, not published for external use: no support, compatibility promise or
> stable interface. Expect breaking changes.

A workbench for testing local AI frameworks across operating systems, GPUs and runtimes, build variants,
quantization, context and offload settings, and batch size. It compares frameworks that offer similar
functions and tunes one framework for this device and memory budget. Each engine keeps its install,
weights, configuration, launching and evidence beside its own guide.

## Workbench

[launch_workbench.bat](bat/browser/launch_workbench.bat) opens the local dashboard: services, catalog
models, GPU state, recent runs and logs, with start, stop, load and unload for the services it owns. The
Speech tab embeds the speech test page. [Guide](scripts/launchers/workbench/README.md).

## Areas

- Engines, launchers and per-engine settings: [scripts index](scripts/README.md)
- Models and downloads: [model catalog](scripts/config/models/catalog.json), [download guide](scripts/download/README.md)
- Benchmarks, tuning and evidence: [benchmark guide](scripts/benchmarks/README.md)
- Tests: [test guide](scripts/tests/README.md)
- New machine setup: [onboarding](notes/ONBOARDING.md)
- Working rules: [AGENTS.md](AGENTS.md), [rules index](.agents/README.md)

## In progress

Pending work lives in five places, registered in [work_queues.py](scripts/review/lists/work_queues.py):

- [TODO](notes/TODO.md): decided local work awaiting its turn.
- [Deferred](scripts/config/shared/deferred.yaml): parked things, joined by subject, each with its cause and
  what would unpark it.
- [Inference engines](scripts/config/shared/inference_engines.yaml): where each inference engine stands here.
- [Upstream](notes/UPSTREAM-INDEX.md): upstream symptoms and the local response.
- [Failure modes](.agents/FAILURES.md): process failures and their guards.

## Layout

Code and configuration in [scripts/](scripts/README.md), routine launchers in [bat/](bat/README.md), notes
in [notes/](notes/). The `data/`, `frameworks/` and `trash/` folders are untracked. Placement rules:
[folder rules](.agents/FOLDERS.md).
