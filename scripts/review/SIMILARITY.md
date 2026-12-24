# Duplicate check

`python -m scripts.review.checks.similarity` is opt-in and needs a model. It starts the cataloged embedding
model, embeds every bullet and sentence in the maintained Markdown, and pairs registry sections that share at
least two units (or one of 25+ words). This mode reads Markdown only, which is why its batch is
[review_document_similarity.bat](../../bat/windows/checks/review_document_similarity.bat) . Python sources are
the `--code` mode below, run by
[review_code_similarity.bat](../../bat/windows/checks/review_code_similarity.bat) .

- Findings are pairs to review.
- The check never edits a document.
- `--threshold` , `--top` and `--strict` tune it, and `--no-server` reuses a running server.
- Tables, code fences and procedural lines are excluded.
- Each run writes `runs/shared-state/generated/shared/similarity/<mode>/<run>/report.json` , which
  dates it and records a content digest per file.

## The next run then

- The next run then says how many files changed since it.
- Those folders are prunable.
- A page that quotes a pair count names the date and build it came from, since counts move as the
  tree changes.

Batches: [review_document_similarity.bat](../../bat/windows/checks/review_document_similarity.bat) ,
[review_code_similarity.bat](../../bat/windows/checks/review_code_similarity.bat) .

- `--code` switches to functions: one chunk per function or method (AST, bodies of 3+ lines), tests
  skipped, threshold 0.95, every pair reported.
- Code duplicates are weaker evidence, so read them as a list rather than a defect count.
- It is part of the [repository review](README.md).
- Renamed structural copies and same-verb writers for one private store fail the deterministic
  [one-way audit](tools/one_way.py).
- This embedding check remains for semantic duplicates whose structure differs.

- Floors, measured on 2026-11-16 over 303 files and 1,753 functions: the shipped floor reports 3
  pairs.
- Dropping to 2 lines and 40 characters reports 31, still a reviewable list, which is what brings a
  renamed copy into view.
- A verbatim matcher does not: pylint's `duplicate-code` found 45 blocks here.
- It missed a copied flag-stripping idiom outright once one identifier was renamed, so the semantic
  check sees a rule re-implemented rather than pasted.
