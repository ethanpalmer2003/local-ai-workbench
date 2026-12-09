# Embedding index research, 2026-12-09

Question: can EmbeddingGemma become a stored, easily updated index over this repo,
using an existing tool instead of a hand-built store? Short answer: yes, on
`sqlite-vec`, with a small in-repo indexer reusing owners this repo already has.
No code was written for this note. The build decision is recorded in
[TODO](../TODO.md).

## What already exists here

- An embeddings client over the local server (`scripts/launchers/embeddings.py`),
  serving the cataloged EmbeddingGemma model.
- A similarity screen (`scripts/review/SIMILARITY.md`) that embeds every bullet
  and sentence in the maintained Markdown and every function body in code mode.
  It recomputes everything per run and keeps no stored vectors between runs.
- Per-file content digests and diffs in `scripts/shared/staleness.py`
  (`manifest`, `changed_since`), which is exactly the stale-detection an
  incremental index needs.
- Chunking rules worth keeping: Markdown units are bullets and sentences with
  tables, code fences, and procedural lines excluded, and code units are whole
  functions of three or more lines.

## Candidates

| Option | Shape | Fit here |
| --- | --- | --- |
| sqlite-vec | One SQLite file, `vec0` virtual tables, pure C, Windows supported, Python package. Pre-v1, so schema changes are possible. | Best fit. The store is one file under `runs/state/`, regenerable like the similarity reports. Upserts and deletes are plain SQL keyed by chunk id. |
| LanceDB | Embedded Rust-backed tables with versioning, hybrid search, and SQL filters. Apache-2.0. | Capable but heavier than the job. Versioning and lakehouse features buy nothing at roughly two thousand units. |
| Chroma | Client-server or embedded mode, large dependency surface. | Heavier, and its client-server shape invites a service this repo does not otherwise run locally. |
| local-sqlite-rag | A ready-made app on sqlite-vec plus FTS5 with SHA-256 dedup and hybrid search. | Proves the sqlite-vec pipeline and its Windows path, but adopts another small project's chunking, CLI, and MCP surface wholesale. |
| FAISS | Index files with no metadata layer. | The repo would still hand-build ids, deletes, and persistence around it. The store problem does not go away. |

## Recommended shape

An in-repo indexer module on sqlite-vec, reusing the three owners above:

1. Chunk with the similarity screen's rules, so the index and the redundancy
   screen read the same units.
2. Key each chunk by file path plus unit hash, and store the file manifest from
   `staleness.manifest` beside the vectors. An update diffs manifests, embeds
   only changed files, and deletes chunks whose files are gone.
3. Embed through the existing local server client, so no new model or endpoint
   appears. The database lives under `runs/state/` and is prunable and
   regenerable, like the similarity reports.
4. Query by embedding the question once and running one KNN over `vec0`, with
   the path and unit text returned for citation.

Two risks to accept knowingly. sqlite-vec is pre-v1, so a future upgrade may
require rebuilding the index file, which is cheap because the builder is
repeatable. And EmbeddingGemma through the ROCm server is the known-good path,
since the Vulkan build crashes on batched embedding requests.

Estimated build is the TODO entry's 2-4 hours once approved. Nothing in this
note authorizes that build.
