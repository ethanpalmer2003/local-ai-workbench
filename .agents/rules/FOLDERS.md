# Folders

- Keys and native-layout overrides: `COMPONENTS` in `scripts/config/project_config.py`. Reuse a key where ownership matches, since a mirror folder has no owner.

| Role | Root + component key |
| --- | --- |
| Install | `frameworks/` |
| Environment | `.venv/` at the repo root, from `uv sync` |
| Model | `data/huggingface/models/` |
| Download | `scripts/download/`: installers and their catalogs |
| Editable config | `scripts/config/`. Model catalogs in `models/`, cross-component settings in `shared/`, shared guides in `notes/` |
| Launcher | Component launchers live under `scripts/launchers/<component>/`. Shared helpers are grouped by purpose under `shared/`. Cross-backend readiness, diagnostics and GPU policy use `runtime/`. Role-wide plumbing stays at the launcher root. |
| Cross-role helpers | `scripts/shared/` when a launcher, a benchmark and a test all call the same module. Helpers stay with their sole role. OS bindings live under `scripts/shared/platform/{windows,linux}/` |
| Repository tools | `scripts/tools/` |
| Repository review checks | `scripts/review/` |
| Test source / UI | `scripts/tests/cases/`, `scripts/tests/ui/` |
| Benchmark source / new results | `scripts/benchmarks/`, `data/benchmarks/` |
| Batch entry | `bat/windows/update_frameworks.bat`. Routines group by role, with root batches and the indexed wrappers excepted |
| App state | `runs/state/` for app data, with new logs, caches and generated pages under `runs/state/{logs,cache,generated}/` |

## Local only

Two ignore files split the untracked tree: the root file holds the heavyweight trees,
[`scripts/.gitignore`](../../scripts/.gitignore) the folders its code writes. All of it is
rebuildable except the local overlay and `trash/` .

| Path | Holds |
| --- | --- |
| `data/` | Weights, video-gen media, SDKs, generated audio/image/video, local overlay. `data/huggingface/hub/` is the Hugging Face cache for benchmark datasets and transient tool downloads only. Installed model weights live under `data/huggingface/models/`. |
| `frameworks/` | Installed engines and build outputs. Four nested git checkouts live inside it (`llamacpp/source`, `audiocpp/additions/source`, `avalon`, `comfyui/rocm`), each on its own branch |
| `trash/` | Moved-out files. The only removal path for nonempty data |
| `.venv/` | The interpreter |
| `runs/state/` | Logs, caches, generated reports, app state |
| `data/benchmarks/`, `runs/tests/` | Run evidence and temp workspaces. [`cleanup.py`](../../scripts/tools/maintenance/cleanup.py) owns evidence layout and retention |
| `data/.env` | Local credentials |
| `.zed/`, `.coverage`, `*.lnk` | Editor and tool state |
- Tool caches live under `runs/state/cache/pytest` and `runs/state/cache/ruff` `__pycache__/` stays beside sources.
- Outside the repo: harness installs and some app state remain. `codebase-memory-mcp` keeps its regenerable call-graph cache under `~/.cache/codebase-memory-mcp` because `CBM_CACHE_DIR` relocation fails to load saved runtime settings. `python -m scripts.review.audit.windows.external_assets` inventories them. Cleanup does not own them.
- Cited evidence stays here, with one curated public subset: the [default stack page](../../notes/GENERATED-DEFAULT-STACK.md).

## Generated data

Generated files split by owner. Ours is everything derived from this tree by our runs: tracked generated
pages, run evidence, state, workspace output, trash, and tool output from our sources (indexes, bytecode,
caches). App is state a third-party program writes for itself here, such as the relocated Strata desktop
state. `python -m scripts.review.audit.generated_files` counts both. Keep numbers live in
[retention.py](../../scripts/shared/retention.py) . Writers replace superseded runs as they land, the push gate
prunes the rest, [cleanup.py](../../scripts/tools/maintenance/cleanup.py) owns evidence retention and
[state_cleanup.py](../../scripts/tools/maintenance/state_cleanup.py) regenerable state. Trash is the only removal
path for nonempty data, emptied after two days. Facts are generated or cited to a run. Prose carries
decisions.

## Naming and grouping

- The layout check audits file types in the root and each role root. The folder rule audits authored folders and framework layout containers.
- Settings: component first `_SERVICE`, `_CLIENT` and `_ASR` state the role `_DIR` binds a `Path` and `_BIN_DIR` an executable.
- Group by purpose. A folder holds at most 20 files, and one file alone fails: it belongs to the parent. `__init__.py` does not count. OS `windows` and `linux` folders may hold one file. Below four is a merge candidate unless it owns a purpose, layout or output identity.
- A role that owns a module keeps it at that role's root even when another role calls it: a benchmark area owns its corpus, scoring and reporting modules. `scripts/shared/` is for modules no role owns, so no role tree needs its own `shared`.
- A name states its scope: a folder says the workload or engine, an entry point says what it runs, and a document uses an uppercase common noun. Widen the behavior, not the name `tests` is test code only and vendor scripts keep their names. General mechanisms live at general owners with domain specifics below them (see [groupings](../../notes/GROUPINGS-INDEX.md)).
- Historical results keep their paths `CasePaths` mirrors sources without empty parallel folders.
- Exceptions are explicit in `COMPONENTS`: shared llama.cpp/Kobold installs, native app casing, ComfyUI typed storage. Preserve portable data, junctions, shared weights and vendor archive internals.

## Moves

- A move updates every consumer in the same change: imports, settings, catalogs, native preferences, batches and docs. Keep sessions and evidence.
- Guard: the layout check. Full review and commands: [checks](CHECKS.md).
