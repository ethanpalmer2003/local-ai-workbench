# Embedding index research, 2026-12-09

Question: can EmbeddingGemma become a stored, easily updated index over this repo,
using an existing tool instead of a hand-built store? Short answer: yes, on
`sqlite-vec` either way. The choice is the ready-made QMD app on that stack, or a
small in-repo indexer reusing owners already here. Trial QMD first. Build the
indexer only if QMD fails on this host. The
decision is recorded in [TODO](../TODO.md).

## What already exists here

- An embeddings client over the local server (`scripts/launchers/embeddings.py`).
- A similarity screen (`scripts/review/SIMILARITY.md`) embedding every bullet and
  sentence in maintained Markdown and every function body in code mode. It keeps
  no stored vectors between runs.
- Per-file digests and diffs in `scripts/shared/staleness.py` (`manifest`,
  `changed_since`), the stale detection an incremental index needs.
- Chunking rules worth keeping: Markdown units are bullets and sentences with
  tables, code fences, and procedural lines excluded. Code units are whole
  functions of three or more lines.

## Candidates

| Option | Shape | Fit here |
| --- | --- | --- |
| sqlite-vec | One SQLite file, `vec0` tables, pure C, Windows supported. Pre-v1. | Best fit for a small indexer. One regenerable file under `runs/state/`. Upserts and deletes are SQL keyed by chunk id. |
| LanceDB | Embedded Rust tables with versioning and hybrid search. | Capable but heavier than roughly two thousand units need. |
| Chroma | Client-server or embedded, large dependency surface. | Heavier, and invites a service this repo does not run. |
| local-sqlite-rag | Ready-made sqlite-vec plus FTS5 app with hybrid search. | Proves the pipeline. Adopts another project's chunking and CLI wholesale. |
| QMD (`@tobilu/qmd`) | Ready-made sqlite-vec plus FTS5 with reranking, query expansion, MCP, and tree-sitter AST chunking. | Strongest candidate if it loads here. See below. |
| FAISS | Index files, no metadata layer. | Ids, deletes, and persistence stay hand-built. |

## QMD, checked 2026-12-09

[QMD](https://github.com/tobi/qmd) (v2.9.0) is the ready-made version of the
sqlite-vec recommendation. It adds BM25, LLM reranking, a fine-tuned
query-expansion model, an MCP server, and `--json` output for agents.
`qmd embed --chunk-strategy auto` chunks code at function, class, and import
boundaries through bundled tree-sitter grammars, Python included. Markdown stays
on 900-token regex chunks. Indexing is incremental by document hash. A
project-local `.qmd/index.yml` keeps collections beside the corpus. Path
contexts return with results.

Costs here: Node 22 or newer (not Bun, which segfaults on Windows native
unload), native addons for better-sqlite3, sqlite-vec, and node-llama-cpp
(windows-x64 prebuilts ship), plus about 2 GB of auto-downloaded models. Those
downloads duplicate the EmbeddingGemma this repo serves. QMD's remote-embeddings
config can instead point at a local OpenAI-compatible endpoint. Typed `vec:`
queries with `--no-rerank` need neither the expansion nor the reranker model.
One open Windows issue has Smart App Control blocking the unsigned
`llama-addon.node`. A trial settles that in minutes. QMD chunking also diverges
from the similarity screen's units, so the index and the redundancy screen would
read different units of the same files.

Trial, 2026-12-09, via `bunx`: collections `notes` (31 Markdown) and `checks`
(21 Python), AST chunking active for Python. Embedding 152 chunks took 27 s
after a 300 MB model download. Native addons loaded with no Smart App Control
block. Two `vec:` questions returned their exact passages first. Expansion and
reranker models were not downloaded.

## Recommended shape

Trial QMD first, through `npx` with no global install: one collection over the
notes, `qmd embed --chunk-strategy auto`, and a few repo questions through `vec:`
queries. If the native addons load and the answers are usable, adopt QMD and
skip the build.

Otherwise an in-repo indexer on sqlite-vec, reusing the owners above:

1. Chunk with the similarity screen's rules, so index and screen read the same
   units.
2. Key each chunk by file path plus unit hash. Store the file manifest from
   `staleness.manifest` beside the vectors. Updates embed only changed files.
3. Embed through the existing local server client. The database lives under
   `runs/state/` and is prunable and regenerable.
4. Query by embedding the question once and running one KNN over `vec0`.

sqlite-vec is pre-v1, so an upgrade may require
rebuilding the index file. The builder is repeatable, so that stays cheap. And
EmbeddingGemma runs on the rolling Vulkan build, which passed a 24-text batched
probe on 2026-12-09. The screened `vulkan-1.1.0` pin stays as the fallback if a
later rolling build regresses.

The QMD trial costs roughly an hour. The indexer build is the TODO entry's 2-4
hours. Nothing in this note authorizes either.
