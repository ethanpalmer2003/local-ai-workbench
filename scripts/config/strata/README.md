# Strata backend configuration

- Pi/backend source: [decode.json](decode.json) (default) and [prefill.json](prefill.json); editable native JSON, never regenerated.
- Which profile to run, what each was measured at and what stays unmeasured: [TUNING.md](TUNING.md). One experimental profile, not the default: [issue-3695 reference](REFERENCE.md).
- Switching: `--config <repo>/scripts/config/strata/prefill.json` on the launch bat, or edit `STRATA.config_path`. A loaded model keeps its settings until restart.
- Default location: `STRATA.config_path` in [launcher_config.py](../../launchers/launcher_config.py).
- Alternate file: `<repo>/bat/launch_strata_pi_agent.bat --config C:/path/to/config.json`.
- Launch host/port/API key: supplied separately by the launcher; API key kept in memory.
- Model paths/load/memory settings: edit `decode.json`; restart the backend.
- Engine/console logs: `runs/state/strata/`.
- Shared source: desktop and Pi use this same file; no config synchronization or regeneration.
- Desktop folder preference: app-managed under the profile tree above; the state copy is historical.
- Desktop re-reads this folder on launch; an open desktop must restart.
- Desktop discovery copies it as `strata-<model-id>.json`; these sources keep role names.
- Original desktop profile and prior preference: preserved in `<repo>/trash/`.
- Shared edits: apply when each backend next starts; an already-loaded model keeps its current settings.
- Backend-only Pi launch: rejects nonempty inherited MCP servers.
- Vision stays off in these profiles. The installed 0.1.60 control starts an image-encoder child from the
  profile's `vision.exe`, which is empty here, and dies with `[WinError 5]` before serving; every profile here
  is a coding one and sends no images, so the flag and block are gone. Add a `strata-vision` component and the
  flag back when a vision run exists.

## App-managed data

The app's profile tree is relocated into this workspace with NTFS directory junctions, so one copy exists:

| Profile path | Real folder under `<repo>/runs/state/strata/` |
| --- | --- |
| `%LOCALAPPDATA%/Strata` | `desktop/` (components, runtime, logs, tuning, install) |
| `%LOCALAPPDATA%/ai.strata.desktop` | `webview/` (WebView2 profile) |

- Agent settings stay in `%USERPROFILE%/.strata`; sessions and host preferences in `home/`; terminal profiles in `terminal/`.
- Record: `relocation.json` in this folder, written when the junctions were recreated after the 0.2.13 reinstall replaced the originals.
- Keep the junctions and their targets; an installer may replace a junction, so recheck after a major update and repeat the move plus `mklink /J` if the app wrote a real folder again.
- Model weights stay under `<repo>/data/`; binaries under `<repo>/frameworks/`; the app updates its engine components inside the relocated `desktop/`.
- A shape can pin its own portable engine: `components/engine/` holds the generic `strata-engine`, while `components/shapes/inkling2/engine/` holds the `strata-inkling` subset. Both are app-managed and are not duplicate installs.
- An older workspace copy made before the reinstall is retired to trash; the table above is the only live mapping.
- After a full installer: [manage_strata_profile.bat](../../../bat/manage/manage_strata_profile.bat) checks the junctions and `--fix` relocates a profile folder the installer recreated.
