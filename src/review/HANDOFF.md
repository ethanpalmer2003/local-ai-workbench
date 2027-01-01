# Handoff to a heavier model

`python -m src.review.tools.handoff` writes a bundle under `runs/shared-state/generated/shared/handoff/<run>/`
for a model that should not read the tree. Mechanical findings already fail the gate, so they are not worth
its attention. The remaining questions need judgment rather than a diff.

## A passing full test comes first

- The bundle is only written after the full validation has recorded a clean run, and the brief opens
  with that run.
- `python -m src.tests.validate` (or [test_full.bat](../../scripts/windows/checks/test_full.bat))
  updates the frameworks, runs the gate and the model-free suite, then both live suites.
- About eleven minutes with live work and two when they skip, with the per-stage ranges in
  [stage times](../config/shared/runners/stage_times.py).
- The stage runner writes `summary.json` beside the run's logs.
- The handoff refuses to build when no run left one, when a stage failed, or when the tree moved
  after the run.

The reviewer role and answer shape start from the [code-review skill](../../.agents/skills/third-party/code-review/SKILL.md), which
vendors obra/superpowers' prompt unedited. The request borrows the essentials for a bundle with no repository to open.
Two files:

- `HANDOFF.md` is rendered from [the brief template](../../.agents/templates/review/HANDOFF.md): the full test
  behind the bundle, the repository shape, where weight sits per folder, and the files ranked by judgment. It
  also carries the evidence the opt-in checks already produced - the last `--code` similarity run with its date.
- `REVIEW-REQUEST.md` is rendered from [the request template](../../.agents/templates/review/REQUEST.md).
  Read the brief and the listed files. Review them for quality from its own knowledge, and avoid the
  listed things: a blacklist, not a checklist of answers.
- `ast_map.json` holds every maintained Python file's public functions with their signature, span and whether
  they carry a docstring, so a reader can judge the shape without opening a file first.


### Only the newest two bundles stay

- Only the newest two bundles stay: a bundle describes one tree, so the current review and the one it replaced are the whole history. `HANDOFF_KEEP` covers the number, and writing a third moves the oldest to trash. A bundle holding a file the builder did not write is kept.

- The similarity block warns when the screen no longer describes the tree.
- It triggers past 25 changed files, older than seven days (`STALE_CHANGES`, `STALE_DAYS` ), or one
  pair naming a file or symbol the tree has since dropped.
- The change count is recomputed from the manifest the report stored, because the report's own
  `changed_since_last` counts what moved before that run instead.
- Either number is a reason to rerun that check rather than to trust a pair count from another day.

The measurements are prompts, never findings: a silent `except` may be deliberate and a long function may be
one switch. How to answer them is in `REVIEW-REQUEST.md`.

Ranking is `3 x silent handlers + broad handlers + 2 x long functions`, plus one for a module past twelve
public functions `--ranked` sets how many files the brief names, and `--out` writes elsewhere. The
thresholds are `LONG_FUNCTION = 60` lines and `WIDE_SURFACE = 12` functions.

It does not run the similarity or duplicate checks, both opt-in and slower than a brief, nor restate a rule
that [code rules](../../.agents/rules/CODE.md) own.
