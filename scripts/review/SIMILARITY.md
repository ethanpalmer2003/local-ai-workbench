# Duplicate check

`python -m scripts.review.checks.similarity` is opt-in and needs a model: it starts the cataloged embedding model,
embeds every bullet and sentence in the maintained Markdown, and lists section pairs that share at least
two units (or one of 25+ words). This mode reads Markdown only, which is why its batch is
[review_document_similarity.bat](../../bat/checks/review_document_similarity.bat). Python sources are the
`--code` mode below, run by [review_code_similarity.bat](../../bat/checks/review_code_similarity.bat). Findings are pairs to review. The check never edits a document.
`--threshold`, `--top` and `--strict` tune it, and `--no-server` reuses a running server. The default start is the
rolling llama.cpp Vulkan build, which passes a 24-text batched embedding probe (re-checked 2026-12-09). If a later
build regresses, pin the screened fallback with `LLAMACPP_EMBEDDINGS_BUILD=vulkan-1.1.0`.
Tables, code
fences and procedural lines are excluded. Each run writes
`runs/state/generated/shared/similarity/<mode>/<run>/report.json`, which dates it and records a content
digest per file, so the next run says how many files changed since it. Those folders are prunable. The dated
[record](../../notes/reviews/EMBEDDINGS-2026-11-10.md) is what survives, so a page that quotes a pair count
names the date it came from. Evidence:
[embedding screen](../../notes/reviews/EMBEDDINGS-2026-11-10.md). Batches:
[review_document_similarity.bat](../../bat/checks/review_document_similarity.bat),
[review_code_similarity.bat](../../bat/checks/review_code_similarity.bat).

`--code` switches to functions: one chunk per function or method (AST, bodies of 3+ lines), tests skipped,
threshold 0.95, every pair reported. Code duplicates are weaker evidence, so read them as a list rather
than a defect count. It is part of the [repository review](README.md).

Floors, measured on 2026-11-16 over 303 files and 1,753 functions: the shipped floor reports 3 pairs, and
dropping to 2 lines and 40 characters reports 31, still a reviewable list, which is what brings a renamed
copy into view. A verbatim matcher does not: pylint's `duplicate-code` found 45 blocks here but missed a
copied flag-stripping idiom outright once one identifier was renamed, so the semantic check is the one that
sees a rule that was re-implemented rather than pasted.
