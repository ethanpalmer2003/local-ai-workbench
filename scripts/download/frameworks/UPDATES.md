# Framework updates

```powershell
<repo>/bat/update_frameworks.bat --check-only
<repo>/bat/update_frameworks.bat --category speech --check-only
<repo>/bat/update_frameworks.bat --only asr
```

- Policy: install the latest release of every engine. The one retained fallback is the screened `vulkan-1.1.0` llama.cpp build, for the engine that changes constantly; an engine that ships releases slowly keeps none, and its previous install is only a trash rollback. [Build selection](../../config/llamacpp/BUILDS.md) owns which tag is the fallback.
- Entry: [update_frameworks.py](update_frameworks.py); [framework_catalog.py](framework_catalog.py) composes catalogs and handlers. Shared download, verification and replacement logic lives in [update_shared.py](update_shared.py); [update_types.py](update_types.py) owns catalog types.
- Categories: `llamacpp` -> [llamacpp/updates.py](llamacpp/updates.py); `speech` -> [audiocpp/updates.py](audiocpp/updates.py) and [tts/updates.py](tts/updates.py); `other` -> [shared/other_updates.py](shared/other_updates.py). ASR entries live in [asr/updates.py](asr/updates.py). Component keys resolve install paths through `framework_install_dir()`.
- Check selected active entries first, print categories/status, then apply. `--category` and `--only KEY` combine; `--only` includes children. Disabled entries remain skipped. Omit `--check-only` to install/update.
- After the catalog passes, a `=== TOOLCHAINS ===` section checks npm, uv and pip themselves against their registries and updates only the ones behind; it is skipped for `--only` and `--category` runs. Logic: [toolchains.py](toolchains.py).
- Output is one aligned table per category, one row per component: `tool`, then the kind that updates it, its status and any version detail. Kinds, ordered in [update_types.py](update_types.py): git fast-forward, github release, npm package, app installer, vendor script, git snapshot, git fast-forward + build, git snapshot + build, pip wheel, local build. A component spanning two kinds is expanded, not repeated, and a count line under each table totals its statuses.
- Every GitHub API call goes through [github.py](github.py), which reads `GITHUB_TOKEN` from `scripts/.env`. Without it, checks share GitHub's anonymous 60 requests/hour limit and start failing as `rate limit exceeded`.
- Detailed logs: `runs/state/logs/shared/framework_updates/`. Native/backend work requires the documented execution context.
- Status detail: `source missing` means the checkout is absent and will be cloned; `git fast-forward + build` and `git snapshot + build` mean the source is current but the binary is stale until it is compiled. `local build` is a build-only entry.
- Local version reads are cached by executable size, mtime and version pattern; a ComfyUI custom-node drift check runs four lookups at once.
- Verify advertised archive SHA256 before replacement; preserve previous installs in trash. Before applying, stop processes using selected update targets (including child processes); if shutdown fails, block all updates. Unrelated services are left running.
- Date-based packages track release timestamp and asset name. Installers run only where the entry declares it: Handy's portable setup (only while the app is missing) and the Electron coding-agent apps, each installed silently and the resulting version re-read; a running app is stopped first. Strata is not checked here: update it in its own app.
- Source entries: `SOURCE UPDATE AVAILABLE; BUILD REQUIRED` (clean checkout, recompile required), `UPSTREAM CHANGED; MANUAL MERGE/REBUILD REQUIRED` (local patches first), or a replayed local commit where `rebase_local` is set.
- `bat/update_frameworks.bat` no longer builds; it reports the source kind plus `+ build` and points at `bat/build_frameworks.bat`. The build itself belongs to [build_frameworks](build_frameworks.py); [Builds](#builds) owns the commands.
- A source that must be compiled reports its source kind plus `+ build`, whatever its repository kind; entries: [UPDATES-COMPONENTS.md](UPDATES-COMPONENTS.md#routes-that-never-update-here).

Per-component install and update specifics are in [UPDATES-COMPONENTS.md](UPDATES-COMPONENTS.md).

## Builds

`bat/build_frameworks.bat` is the build owner; `--build` runs and times the selected targets.

```powershell
bat/build_frameworks.bat
bat/build_frameworks.bat --build --only hrx
python -m scripts.download.frameworks.build_frameworks --check
```

- Targets: Avalon, AudioCpp HIP, HRX and RDNA. AudioCpp HIP compiles `audiocpp/additions/source` as it stands; its catalog row and the `audiocpp/rocm` zip stay parked. Whisper has a native-build handler; Loom has no build.
- Status: `current` (recorded source matches), `stale` (source moved), `missing` (no binary), `no record` (binary without a build record), `source missing` (checkout absent).
- A source update keeps the old binary; it becomes `stale`, not deleted. HRX `--install` replaces the runtime with rollback.

## HRX

The three HRX repositories update like any source row: a clean checkout fast-forwards, reports `BUILD REQUIRED`, and never applies the local fix registry. The registry is separate and deferred; `hrx/build.py` builds upstream alone unless `--with-fixes` is passed.

```powershell
python -m scripts.download.frameworks.llamacpp.hrx.build --merge --install
python -m scripts.download.frameworks.llamacpp.hrx.build --merge --install --with-fixes
```

- Source update: clean checkouts fast-forward; dirty/local commits require review/merge. Preserve patches under `runs/state/llamacpp/hrx/source-patches/`.
- Build: merge/build/validate/install with rollback; omit `--install` for staged candidate. `--validate-only` reuses build output. `--with-fixes` applies the registry after the merge; the default tests upstream alone. Runtime checks are live work, not ordinary static verification.
- Restore checkpoints with `scripts.download.frameworks.llamacpp.hrx.prepare`; [evidence/limits](../../config/llamacpp/HRX.md).
- AMD ROCm nightly index: https://nightly.repo.amd.com/rocm/core/tarball/ ; no automatic SDK install.

ASR-only catalog: [asr/updates.py](asr/updates.py), selected with `--category asr` or `--only asr`. NeMo-Speech.cpp, speech.cpp, CrispASR and FunASR use official stable Windows Vulkan releases under `frameworks/asr/<runtime>/vulkan/`. Shared AudioCpp/Sherpa installations retain one owner instead of duplicate ASR installs. [Installed versions and limits](../../../notes/asr/ASR-DOWNLOADS.md).
