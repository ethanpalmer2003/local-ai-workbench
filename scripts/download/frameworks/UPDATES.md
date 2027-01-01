# Framework updates

```text
<repo>/bat/windows/update_frameworks.bat --check-only
<repo>/bat/windows/update_frameworks.bat --category llm-chat --check-only
<repo>/bat/windows/update_frameworks.bat --only asr
```

- Policy: install the latest aged release of every engine (see [aged adoption](../README.md#aged-adoption)). The retained fallback is the llama.cpp stable build as `vulkan-stable`, refreshed from the latest stable tag's nightly. Slow-shipping engines keep none. the previous install is only a trash rollback. [Build selection](../../config/llamacpp/BUILDS.md) covers the fallback.
- Entry: [update_frameworks.py](update_frameworks.py). [framework_catalog.py](framework_catalog.py) composes catalogs and handlers. Shared download, verification and replacement logic lives in [update_shared.py](update_shared.py). [update_types.py](update_types.py) covers catalog types.
- Groups: output sections use the purpose tree from [framework_taxonomy.py](../../config/shared/framework_taxonomy.py): parent sections (LLM, Speech, Media) with leaf subheadings, then `harnesses`, `benchmarks`, `review`, `tools`. A component serving several purposes is listed under each leaf. `--category` takes a parent (`llm`), a leaf (`asr`) or a tool group. Catalogs: [llamacpp/updates.py](llamacpp/updates.py), [speech/both/audiocpp/updates.py](speech/both/audiocpp/updates.py), [speech/asr/updates.py](speech/asr/updates.py), [shared/other_updates.py](shared/other_updates.py). Component keys resolve install paths through `framework_install_dir()`.
- Check selected active entries first, print categories/status, then apply. `--category` and `--only KEY` combine `--only` includes children. Disabled entries remain skipped unless `--only <catalog-key> --reinstall` names one for an explicit reinstall. Omit `--check-only` to install/update.
- Retire a framework from routine checks without removing its reinstall recipe: `python -m scripts.tools.maintenance.framework_admin retire KEY --reason TEXT --apply`; it records the tool in [deactivated.yaml](../../config/shared/deactivated.yaml), archives installs to trash, and regenerates generated pages. Use `--other-root PATH` to archive the same component from another checkout.
- After the catalog passes, a `=== TOOLCHAINS ===` section checks npm, bun, uv and pip themselves against their registries and updates only the ones behind. It is skipped for `--only` and `--category` runs. Logic: [toolchains.py](toolchains.py).

## Output is one aligned

- Output is one aligned table per purpose group, one row per component: `tool`, then the kind that
  updates it, its status and any version detail. Kinds, ordered in [update_types.py](update_types.py):
  git fast-forward, github release, npm package, uv tool, app installer, vendor script, git snapshot, git
  fast-forward + build, git snapshot + build, pip wheel, local build.
- A component spanning two kinds is expanded, not repeated, and a count line under each table totals
  its statuses.
- Every GitHub API call goes through [github.py](github.py), which reads `GITHUB_TOKEN` from `data/.env`. Without it, checks share GitHub's anonymous 60 requests/hour limit and start failing as `rate limit exceeded`.
- Detailed logs: `runs/shared-state/logs/shared/framework_updates/`. Native/backend work requires the documented execution context.
- Status detail: `source missing` means the checkout is absent and will be cloned `git fast-forward + build` and `git snapshot + build` mean the source is current but the binary is stale until it is compiled. `local build` is a build-only entry.

## Local version reads are

- Local version reads are cached by executable size, mtime and version pattern. A ComfyUI custom-node drift check runs four lookups at once.
- Verify advertised archive SHA256 before replacement. Preserve previous installs in trash. Before applying, stop processes using selected update targets (including child processes). If shutdown fails, block all updates. Unrelated services are left running.
- Date-based packages track release timestamp and asset name. Installers run only where the entry declares it: the Electron coding-agent apps, each installed silently and the resulting version re-read. A running app is stopped first. Strata is not checked here: update it in its own app.
- Source entries: `SOURCE UPDATE AVAILABLE; BUILD REQUIRED` (clean checkout, recompile required) or `UPSTREAM CHANGED; MANUAL MERGE/REBUILD REQUIRED` (local commits or unknown edits block the pull). Registry patches revert before an update. patches apply only at build.
- `bat/windows/update_frameworks.bat` no longer builds. It reports the source kind plus `+ build` and points at `bat/windows/build_frameworks.bat`. The build itself belongs to [build_frameworks](build_frameworks.py). [Builds](#builds) covers the commands.

## A source that must

- A source that must be compiled reports its source kind plus `+ build`, whatever its repository kind. Entries: [UPDATES-COMPONENTS.md](UPDATES-COMPONENTS.md#routes-that-never-update-here).

Per-component specifics are in [UPDATES-COMPONENTS.md](UPDATES-COMPONENTS.md), including the review tools.

## Builds

`bat/windows/build_frameworks.bat` is the build owner `--build` runs and times the selected targets.

```text
bat/windows/build_frameworks.bat
bat/windows/build_frameworks.bat --build --only hrx
python -m scripts.download.frameworks.build_frameworks --check
```

- Targets: Avalon, Whisper, HRX and RDNA, plus a deferred AudioCpp HIP arm that runs only when named. AudioCpp itself updates from its Vulkan and ROCm release zips. Loom has no build.
- Status: `current` (recorded source matches), `stale` (source moved), `missing` (no binary), `no record` (binary without a build record), `source missing` (checkout absent).
- A source update keeps the old binary. It becomes `stale`, not deleted. HRX `--install` replaces the runtime with rollback.

## HRX

The three HRX repositories update like any source row: checkouts fast-forward and report
`BUILD REQUIRED` . Registry fixes revert before updates. builds apply applicable fixes and warn on drift.

```text
python -m scripts.download.frameworks.llamacpp.hrx.windows.build --merge --install
python -m scripts.download.frameworks.llamacpp.hrx.windows.build --merge --install --with-fixes
```

- Source update: fast-forward. registry fixes revert first. Other edits need review/merge. patches stay under `runs/framework-state/llamacpp/hrx/source-patches/`.
- ROCr bitcode needs `rocm-device-lib-path`. therock clang misses gfx1170 libraries automatically.
- Build: merge/build/validate/install with rollback. Omit `--install` for staging. `--validate-only` reuses output. Builds apply applicable fixes. drifted ones warn. Runtime checks are live work.
- Restore checkpoints with `scripts.download.frameworks.llamacpp.hrx.prepare`. [evidence/limits](../../config/llamacpp/windows/HRX.md).
- AMD ROCm nightly index: https://nightly.repo.amd.com/rocm/core/tarball/ . No automatic SDK install.

ASR-only catalog: [speech/asr/updates.py](speech/asr/updates.py) , selected with `--category asr` or `--only asr` .
NeMo-Speech.cpp, speech.cpp, CrispASR and FunASR use official stable Windows Vulkan releases under
`frameworks/asr/<runtime>/vulkan/` . [Installed versions and limits](../../launchers/speech/asr/FILE-ENGINES.md#downloads-and-models) .
