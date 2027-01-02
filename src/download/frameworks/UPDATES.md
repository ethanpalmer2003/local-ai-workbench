# Framework updates

```text
update_frameworks.bat/.sh --check-only
update_frameworks.bat/.sh --defaults
update_frameworks.bat/.sh --category llm-chat --check-only
update_frameworks.bat/.sh --only asr
```

The master setup and update pass is `update_all.bat/.sh`. It
syncs the Python environment, runs this updater with toolchains and host prerequisites, updates
models, fetches benchmark corpora and builds sources. These commands run only the framework step.

## Catalog and selection

- Policy: [aged adoption](../README.md#aged-adoption). Release lists page to the newest asset-matching release
  outside the window. The `vulkan-stable` fallback is described in [Build selection](../../config/llamacpp/BUILDS.md).
- Linux release patterns that embed an Ubuntu version use the host Ubuntu release and fall back
  to 24.04 when that asset is unavailable.
- Catalog, active rows and update kinds: [framework_catalog.py](framework_catalog.py) and
  [update_types.py](update_types.py). Shared download, verification and replacement logic:
  [update_shared.py](update_shared.py). Paths resolve through `framework_install_dir()`.
- Group headings follow the purpose tree in [framework_taxonomy.py](../../config/shared/framework_taxonomy.py).
  `--category` takes a parent, leaf or tool group.
- Check active entries first, print categories and status, then apply. `--only` includes children and
  combines with `--category`. Inactive rows skip routine updates. `--only KEY --reinstall` selects one.
  `--defaults` selects the essential default frameworks and chat interfaces on this host, including
  ComfyUI when active. Build-only llama.cpp additions are excluded.
  Omit `--check-only` to install or update.

## Update and retire

- Retire with `python -m src.tools.maintenance.framework_admin retire KEY --reason TEXT --apply`. It
  records non-LLM rows in [deactivated.yaml](../../config/shared/deactivated.yaml), archives installs to
  trash and regenerates generated pages. Mark an LLM engine inactive in
  [inference_engines.yaml](../../config/shared/inference_engines.yaml) with its status and reason.
  `retire` refuses LLM rows so the two owners cannot diverge. `--other-root PATH` archives another checkout.
- A full run checks installed npm, bun, uv and pip against their registries and updates the ones
  behind. Missing toolchains are reported, not installed. This is skipped for `--only` and
  `--category`. Logic: [toolchains.py](toolchains.py).
- A full run installs missing host build prerequisites and updates behind ones: CMake, Ninja,
  Vulkan SDK, ROCm SDK, Visual Studio Build Tools, Git, the Linux C++ compiler and eSpeak NG.
  `--check-only` reports only. Details and the full requirement list:
  [prerequisites](PREREQUISITES.md). Logic: [prerequisites.py](prerequisites.py).

## Output

- Output is one aligned table per purpose group, with a row per component. Update kinds are owned by
  [update_types.py](update_types.py).
- Every GitHub API call goes through [github.py](github.py), which reads `GITHUB_TOKEN` from `data/.env`.
- Logs live under `runs/shared-state/logs/shared/framework_updates/`.

## Safety

- Verify advertised SHA256 before replacement. Keep previous installs in trash. Stop services using
  selected targets before applying. a failed stop blocks all updates. Unrelated services stay running.
- Date-based packages track release timestamp and asset name. Installers run only where the entry
  declares one.
- Source entries report `SOURCE UPDATE AVAILABLE; BUILD REQUIRED` or
  `UPSTREAM CHANGED; MANUAL MERGE/REBUILD REQUIRED`. Registry patches revert before an update and
  apply only at build.
- `update_frameworks.bat/.sh` never builds. It flags source updates plus `+ build`. `update_all.bat/.sh` runs
  the build step. Targeted builds use [build_frameworks.py](build_frameworks.py).

## Builds

```text
build_frameworks.bat/.sh
build_frameworks.bat/.sh --build --only hrx
python -m src.download.frameworks.build_frameworks --check
```

- Targets and deferred flags: `TARGETS` in [build_frameworks.py](build_frameworks.py). `--check` prints
  status. `--build` compiles the selected non-deferred targets.
- Status: `current`, `stale`, `missing`, `no record`, `source missing`.
- A source update keeps the old binary as `stale`. HRX `--install` replaces its runtime with rollback.

## HRX

```text
python -m src.download.frameworks.llamacpp.hrx.windows.build --merge --install
python -m src.download.frameworks.llamacpp.hrx.windows.build --merge --install --with-fixes
```

- Merge, build, validate, install and restore behavior lives with the HRX build module.
  Local patches: [fix registry](llamacpp/hrx/fixes/fixes.json).
- Full updates install or update host SDKs with the other prerequisites. Their fallback pins live in
  [windows/paths.py](../../shared/platform/windows/paths.py). Installed folders are selected by
  the platform path bindings. See [prerequisites](PREREQUISITES.md).
