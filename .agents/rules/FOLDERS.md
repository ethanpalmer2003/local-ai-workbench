# Folders

- Keys, overrides and declared mirrors live in `COMPONENTS`. This page states principles and names owners, so renames cannot stale it.
- Frameworks group as `frameworks/<general>/<component>`. Other roots use the plain key.
- Speech is a real category. ASR and AudioCpp live under `speech/` everywhere.
- Inside every `speech/` root children group engines by direction: `asr`, `tts`, `both`. The mirror audit enforces it everywhere.
- Top level mirrors must match their declaration. Leaves inherit parents. Test purpose folders are exempt.

| Role | Root + component key |
| --- | --- |
| Install | `frameworks/` |
| Environment | `.venv/` at the repo root, from `uv sync` |
| Model | `data/<component>/` |
| Source | `src/`: Python packages for configuration, launchers, downloads, benchmarks, tools, review and tests |
| Download | `src/download/`: installers and their catalogs |
| Editable config | `src/config/`. Model catalogs in `models/`, cross-component settings in `shared/`, shared guides in `docs/` |
| Launcher | Component launchers live under `src/launchers/<component>/`. Shared helpers are grouped by purpose under `shared/`. Cross-backend readiness, diagnostics and GPU policy use `runtime/`. Role-wide plumbing stays at the launcher root. |
| Cross-role helpers | `src/shared/` when a launcher, a benchmark and a test all call the same module. Helpers stay with their sole role. OS bindings live under `src/shared/platform/{windows,linux}/` |
| Repository tools | `src/tools/` |
| Repository review checks | `src/review/` |
| Test source | `src/tests/cases/` |
| UI | `src/launchers/workbench/ui/` |
| Benchmark source / new results | `src/benchmarks/`, `data/benchmarks/` |
| Main launcher | `bin/{windows,linux}/`: primary entry points that start a stack or the workbench |
| Helper wrapper | `scripts/{windows,linux}/`: helper tasks grouped by role, with shared runners at the root |
| App state | `runs/state/` general, `runs/framework-state/` framework-owned, `runs/shared-state/` shared buckets (`logs/`, `cache/`, `generated/`, `shared/`) |

## Local only

Two ignore files split the untracked tree: the root file holds the heavyweight trees,
[`src/.gitignore`](../../src/.gitignore) the folders its code writes. All of it is
rebuildable except the local overlay and `trash/` .

| Path | Holds |
| --- | --- |
| `data/` | Installed model roots in `data/<component>/`, video-gen media, SDKs, generated audio/image/video, local overlay. `data/huggingface/` is only the Hugging Face cache and transient download landing. |
| `frameworks/` | Installed engines and build outputs. Nested git checkouts live inside it, each on its own branch. The exact checkout list is owned by the framework catalog, not restated here. |
| `trash/` | Moved-out files. The only removal path for nonempty data |
| `.venv/` | The interpreter |
| `runs/state/`, `runs/framework-state/`, `runs/shared-state/` | General, framework-owned and shared app state |
| `data/benchmarks/`, `runs/tests/`, `runs/temp/` | Run evidence and temporary workspaces. [`cleanup.py`](../../src/tools/maintenance/cleanup.py) covers evidence layout and retention |
| `data/.env` | Local credentials |
| `.zed/`, `.commandcode/`, `.coverage`, `*.lnk` | Editor and tool state |
- Tool and interpreter caches stay beside their owners.
- Cited evidence stays here, with one curated public subset: the [default stack page](../../docs/GENERATED-DEFAULT-STACK.md).

## Generated data

Generated files split by owner. `generated_files` counts ours against app state. Retention numbers live in
[retention.py](../../src/shared/retention.py). [cleanup.py](../../src/tools/maintenance/cleanup.py)
covers evidence retention. [state_cleanup.py](../../src/tools/maintenance/state_cleanup.py) covers regenerable
state. Trash is the only removal path for nonempty data.

## Naming and grouping

- The layout check audits file types in the root and each role root. The folder rule audits authored folders and framework layout containers.
- Settings: component first `_SERVICE`, `_CLIENT` and `_ASR`. `_DIR` binds a `Path` and `_BIN_DIR` an executable.
- Group by purpose. A folder holds at most 20 files, and one file alone fails: it belongs to the parent. `__init__.py` does not count. Harness `locale` bundles, and OS `windows` and `linux` folders, may hold one file. Below four is a merge candidate unless it covers a purpose, layout or output identity.
- A role that covers a module keeps it at its root even when another role calls it. `src/shared/` holds modules no role covers.
- A name states its scope: a folder names the workload or engine, an entry point names what it runs, and a document uses an uppercase common noun. `tests` is test code only and vendor scripts keep their names. General mechanisms live at general owners with domain specifics below them (see [groupings](../../docs/GENERATED-GROUPINGS.md)).

### Historical results keep their

- Historical results keep their paths `CasePaths` mirrors sources without empty parallel folders.
- Exceptions are explicit in `COMPONENTS`: shared llama.cpp/Kobold installs, native app casing, imagegen and videogen typed storage. Preserve portable data, junctions, shared weights and vendor archive internals.

## Moves

- A move updates every consumer in the same change: imports, settings, catalogs, native preferences, batches and docs. Keep sessions and evidence.
- Guard: the layout check for registration and naming, the mirror audit for declared mirrors and framework grouping. Full review and commands: [checks](CHECKS.md).
