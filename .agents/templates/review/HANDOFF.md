# Handoff brief

Read this, then the files under **Where to look first**. The rest of the repository does not have to
be read to judge them: the mechanical findings are already the gate's job, and this bundle omits them.

{{run}}

## What this is

- A workspace for testing local AI frameworks across operating systems, GPUs and runtimes.
- It covers build variants, quantization, context and offload settings, and batch size through
  launchers, catalog updaters, benchmarks, a test suite and the review gate.
- Rules live in `.agents/rules/CODE.md`. Gate sections and levels live in
  `.agents/rules/CHECKS.md`.
- A change lands through `python -m scripts.review` and `python -m scripts.tests.run`, both scoped
  to the change and both taking `--all`.

## The shape

{{shape}}

## Where the weight sits

| Area | Files | Weight |
| --- | ---: | ---: |
{{areas}}

## Where to look first

Ranked by how much judgment a file asks for, not by how long it is.

| File | Lines | Public functions | Silent handlers | Broad handlers | Long functions |
| --- | ---: | ---: | ---: | ---: | ---: |
{{ranked}}

{{evidence}}

## The instruction

`REVIEW-REQUEST.md` beside this file is what the reviewer is handed. `ast_map.json` beside this file
holds every file's public functions, signatures and span, for a reader that wants the shape without
opening a single file.
