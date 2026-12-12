# Folders

- Keys and native-layout overrides: `COMPONENTS` in `scripts/config/project_config.py`. Reuse a key where ownership matches, since a mirror folder has no owner.

| Role | Root + component key |
| --- | --- |
| Install | `frameworks/` |
| Environment | `.venv/` at the repo root, from `uv sync` |
| Model | `data/huggingface/models/` |
| Download | `scripts/download/`: installers and their catalogs |
| Editable config | `scripts/config/`. Model catalogs in `models/`, cross-component settings in `common/`, shared guides in `notes/` |
| Launcher | Component launchers live under `scripts/launchers/<component>/`. Shared helpers are grouped by purpose under `shared/`. Cross-backend readiness, diagnostics and GPU policy use `runtime/`. Role-wide plumbing stays at the launcher root. |
| Cross-role helpers | `scripts/shared/` when a launcher, a benchmark and a test all call the same module. A helper one role owns stays with that role |
| Repository tools | `scripts/tools/` |
| Repository review checks | `scripts/review/` |
| Test source / UI | `scripts/tests/cases/`, `scripts/tests/ui/` |
| Benchmark source / new results | `scripts/benchmarks/`, `runs/benchmarks/` |
| Batch entry | `bat/update_frameworks.bat`. Routines group by role, with root batches and the indexed wrappers excepted |
| App state | `state/` for app data, with new logs, caches and generated pages under `state/{logs,cache,generated}/` |

## Local only

Two ignore files split the untracked tree: the root file holds the heavyweight trees, [`scripts/.gitignore`](../scripts/.gitignore) the folders its code writes. None of it ships, and all of it is rebuildable except the local overlay and `trash/`.

| Path | Holds |
| --- | --- |
| `data/` | Weights, video-gen media, SDKs, generated audio/image/video, local overlay. `data/huggingface/hub/` is the Hugging Face cache for benchmark datasets and transient tool downloads only. Installed model weights live under `data/huggingface/models/`. |
| `frameworks/` | Installed engines and build outputs. Four nested git checkouts live inside it (`llamacpp/source`, `audiocpp/additions/source`, `avalon`, `comfyui/rocm`), each on its own branch |
| `trash/` | Moved-out files. The only removal path for nonempty data |
| `.venv/` | The interpreter |
| `state/` | Logs, caches, generated reports, app state |
| `runs/benchmarks/`, `runs/tests/` | Run evidence and temp workspaces. Evidence runs sit at `<root>/<area>/<case>/[<os>-<gpu>/]<outcome>/<date>/<epoch-id>/` (benchmarks carry the platform segment): the epoch leaf sorts chronologically, and [`cleanup.py`](../scripts/tools/maintenance/cleanup.py) owns retention |
| `scripts/.env` | Local credentials |
| `.zed/`, `.coverage`, `*.lnk` | Editor and tool state |
- Tool caches live under `runs/state/cache/pytest` and `runs/state/cache/ruff` `__pycache__/` stays beside sources.
- Outside the repo: `~/.cache/lemonade`, `~/.cache/qmd`, and `~/.cache/codebase-memory-mcp` hold tool caches and downloaded models. `~/.bun`, the npm global root, and `~/.local/bin` hold Bun, Pi, and indexer shims. Cleanup does not own them.
- Cited evidence stays here, with one curated public subset: the [default stack page](../notes/GENERATED-DEFAULT-STACK.md).

## Generated data

Generated files split by owner. Ours is everything derived from this tree by our runs: tracked generated pages, run evidence, state, workspace output, trash, and tool output from our sources (indexes, bytecode, caches). App is state a third-party program writes for itself here, such as the relocated Strata desktop state. `python -m scripts.tools.diagnostics.generated_files` counts both. Keep numbers live in [retention.py](../scripts/shared/retention.py). Writers replace superseded runs as they land, the push gate prunes the rest, [cleanup.py](../scripts/tools/maintenance/cleanup.py) owns evidence retention and [state_cleanup.py](../scripts/tools/maintenance/state_cleanup.py) regenerable state. Trash is the only removal path for nonempty data, emptied after two days.

## Naming and grouping

- The layout check audits file types in the root and each role root.
- Settings: component first `_SERVICE`, `_CLIENT` and `_ASR` state the role `_DIR` binds a `Path` and `_BIN_DIR` an executable.
- Group by purpose. A folder holds at most 20 direct files, and one file alone fails: it belongs to the parent. `__init__.py` does not count: a one-module package reads as one file. Below four it is a merge candidate unless it owns a purpose, a layout or an output identity.
- A role that owns a module keeps it at that role's root even when another role calls it: a benchmark area owns its corpus, scoring and reporting modules. `scripts/shared/` is for modules no role owns, so no role tree needs its own `shared`.
- A name states its scope: a folder says the workload or engine, an entry point says what it runs, and a document uses an uppercase common noun. Widen the behavior, not the name `tests` is test code only and vendor scripts keep their names. General mechanisms live at general owners with domain specifics below them (see [groupings](../notes/GROUPINGS-INDEX.md)).
- Historical results keep their paths `CasePaths` mirrors sources without empty parallel folders.
- Exceptions are explicit in `COMPONENTS`/`MODEL_ALIASES`: shared llama.cpp/Kobold installs, native app casing, ComfyUI typed storage. Preserve portable data, junctions, shared weights and vendor archive internals.

## Moves

- A move updates every consumer in the same change: imports, settings, catalogs, native preferences, batches and docs. Keep sessions and evidence.
- Guard: the layout check. Full review and commands: [checks](CHECKS.md).
