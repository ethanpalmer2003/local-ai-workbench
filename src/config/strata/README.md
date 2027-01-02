# Strata backend configuration

- Pi/backend source: [strata.json](strata.json), one file with a shared block and per-model entries. The loader generates per-model files into state (`runs/shared-state/generated/strata/profiles/`). Never edit the generated files. Strata desktop discovery only reads its own install folder (`STRATA_INSTALL_DIR` or `%LOCALAPPDATA%\Strata\install`), never this folder.
- Current profile choices and measurement references live with [strata.json](strata.json) and [MODEL-COMPARISONS.md](../../benchmarks/MODEL-COMPARISONS.md).
- Switching: `--config <repo>/src/config/strata/<model>.json` (generated) on the launch bat, or edit `STRATA.config_path`. A loaded model keeps its settings until restart.
- Saved connection loading: [connections.py](connections.py). Default location: `STRATA.config_path` in [clients.py](../coding_agent/clients.py).
- Alternate file: `python -m src.launchers.strata.strata_pi --config C:/path/to/config.json`.

## Launch host/port/API key

- Launch host/port/API key: supplied separately by the launcher. API key kept in memory.
- Model paths/load/memory settings: edit the model's entry in `strata.json` (shared fields once in its shared block). Restart the backend.
- Engine/console logs: `runs/framework-state/strata/`.
- Shared source: desktop and Pi use this same file. No config synchronization or regeneration.
- Desktop folder preference: app-managed under the profile tree above. The state copy is historical.

## Desktop re-reads this folder

- Desktop re-reads this folder on launch. An open desktop must restart.
- Desktop discovery copies it as `strata-<model-id>.json`. These sources keep role names.
- Original desktop profile and prior preference: preserved in `<repo>/trash/`.
- Shared edits: apply when each backend next starts. An already-loaded model keeps its current settings.
- Backend-only Pi launch: rejects nonempty inherited MCP servers.

## Vision stays off in

- Vision stays off in these profiles. The installed 0.1.60 control starts an image-encoder child from the
  profile's `vision.exe`, which is empty here, and dies with a permission error before serving. Every profile here
  is a coding one and sends no images, so the flag and block are gone. Add a `strata-vision` component and the
  flag back when a vision run exists.

## App-managed data

The app's profile tree is relocated into this workspace with NTFS directory junctions, so one copy exists:

| Profile path | Real folder under `<repo>/runs/framework-state/strata/` |
| --- | --- |
| `%LOCALAPPDATA%/Strata` | `desktop/` (components, runtime, logs, tuning, install) |
| `%LOCALAPPDATA%/ai.strata.desktop` | `webview/` (WebView2 profile) |

- The user profile's `.strata` is a junction to `home/` ([all external pointers](../HARNESS-STATE.md#external-pointers-into-the-workspace)). sessions and host preferences are in `home/`, and terminal profiles in `terminal/`.
- Record: `relocation.json` in this folder, written when the junctions were recreated after the 0.2.13 reinstall replaced the originals.
- Keep the junctions and their targets. An installer may replace a junction, so recheck after a major update and repeat the directory move if the app wrote a real folder again.
- Model weights stay under `<repo>/data/`. Binaries under `<repo>/frameworks/`. The app updates its engine components inside the relocated `desktop/`.
- A shape can pin its own portable engine under `components/shapes/<shape>/engine/`. Both are app-managed and are not duplicate installs.

### An older workspace copy

- An older workspace copy made before the reinstall is retired to trash. The table above is the only live mapping.
- After a full installer: [manage_strata_profile.bat](../../../scripts/windows/manage/manage_strata_profile.bat) checks the junctions and `--fix` relocates a profile folder the installer recreated.
