# Code search on this machine

Two graph tools answer structural questions, both installed and active in the desktop profile. Neither
ranks with a neural embedding model. Codebase Memory adds an FTS5 table and token vectors but loads
no model. Graphify is AST extraction only, so semantic near-duplicate work still belongs to
[similarity](../../scripts/review/checks/similarity.py).

| Tool | Install | Index | Query |
| --- | --- | --- | --- |
| Codebase Memory (`cbm_*` tools) | `uv tool install codebase-memory-mcp`, then toggle the bundle so the plugin resolves the runtime | `codebase-memory-mcp cli index_repository '{"repo_path": "<repo>"}'`. Live sizes from `python -m scripts.review.registries.index_status`. Excludes `.git`, `.venv`, `data`, `.pytest_cache`, `node_modules`. UI on `http://localhost:9749/` | `cbm_trace`, `cbm_search`, `cbm_snippet`, `cbm_arch` |
| Graphify (`dsh-graphify`, `graphify` CLI) | plugin bundle plus `uv tool install 'graphifyy[mcp]'` | `graphify update <repo> --no-cluster`, then `cluster-only --no-label` and `export wiki`. Live sizes from `python -m scripts.review.registries.index_status`, no model needed | `graphify affected`, `god-nodes`, `path`, `explain` `query` needs community labels |

Default choice: Codebase Memory for callers, snippets and name lookup. Graphify for architecture, hubs and
shortest paths `git grep` and `git ls-files` for text and filenames. Nothing forces a search
method. It records what each measured best at. QMD exposes MCP tools `query`, `get`, `multi_get`, `status`
and `metadata` (`tools.qmd.query` in Code Mode). There is no `search` MCP tool, only the CLI `qmd search`.

Measured on this repository: for `http_ready`, `cbm_trace` inbound reported 62 callers where `graphify affected`
at depth 2 reported 11, so Codebase Memory is the better caller tool and Graphify the better architecture map.

## Keeping the indexes current

All three are snapshots taken when a command runs. Nothing watches this repository: the plugin never
constructs the `RepositoryWatcher` it ships, and a probe file added mid-session was still absent from
`cbm_search` afterwards. `index_status` reported `watched: false` with the timestamp unchanged.

- A stale index answers confidently about code that has moved, so a commit refreshes them.
- `scripts/tools/refresh_index.py` is a `post-commit` hook. All rebuilds start detached so the
  commit returns first.
- The call graph takes 2 to 5 s. Graphify 15-25 s whatever changed including the wiki export. QMD
  update plus embed seconds to about a minute.
- Each writes its `[OK]` line to `runs/shared-state/logs/shared/index-refresh.log` .

A docs-only commit skips Graphify, and a second refresh prints `[SKIP]` while the relevant lock is held
(`index-refresh.lock`, `codebase-memory-refresh.lock` , or `qmd-refresh.lock` ). Run it by hand with
`python -m scripts.tools.refresh_index --paths ...` . `pre-commit install --hook-type post-commit` writes the
hook into a fresh clone.

1. Codebase Memory: `codebase-memory-mcp cli index_repository --repo-path <repo> --mode fast` rewrites
   `~/.cache/codebase-memory-mcp/C-AI.db` (21 tables: `nodes`, `edges`, `nodes_fts`, `node_vectors`,
   `token_vectors`). The full corpus in 2 to 4 s.
2. Graphify: `graphify update <repo> --no-cluster`, then `graphify cluster-only <repo> --no-label --no-viz`
   the full corpus, code only. It re-extracts 40-odd files every run, so the
   cost is flat rather than proportional to the change.
3. QMD: `qmd update` rescans the collections in `.qmd/index.yaml` (notes, agents, code, guides), then
   `qmd embed` embeds changed chunks. The MCP server does not notice deletions by itself, so the update
   pass matters as much as the embed. Costs scale with the change: a docs-only commit is seconds.
4. Upgrades are separate from refreshes: `codebase-memory-mcp update -y` replaces the versioned binary the
   `~/.local/bin` shim points at, `graphify` updates as a uv tool, and the two DSH bundles through
   [plugin_manager](windows/DEEPSEEK-HARNESS.md).


### The dsh Graphify bundle

The dsh Graphify bundle needs the plugin cloned (`QuantumKuba/dsh-graphify-plugin`) and then
`npm install --omit=dev`: a tarball or link install cannot import `@deepseek-ai/schemastery`. Its graph sits in
`graphify-out/` at the root, the canonical path its MCP server requires and `.gitignore` keeps untracked. A
code-only rebuild needs no model.

Semantic ranking exists but is unused. `CBM_SEMANTIC_ENABLED` gates a pass that `index_repository --mode
full|moderate` runs and `fast` skips. It saves per-token vectors weighted by IDF and scores per keyword with a
minimum cosine, no model file and no server. The `cbm_*` tools never send `semantic_query`, and on `http_ready`
that ranking returned 0.03 against its 0.75 threshold.

- Text search: prefer `git grep` or a tracked-file list (`git ls-files`, 729 files in 0.06 s) over
  a filesystem walk.
- A walk from this root also descends into `data/`, `frameworks/` and `state/` and had not finished
  after 60 s, which is why an unscoped search feels slow.
- Pointing one at a directory with an include filter is the fast path.
- Blocking the root is unnecessary when the search reads tracked files.
