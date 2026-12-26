# External pointers into the workspace

Six NTFS directory junctions outside `<repo>` point into it. Their real files live under `<repo>`.
The outside path is only the fixed location an app expects. Keep these links and their targets
together when moving or restoring state.

| Outside pointer | Target inside `<repo>` | Owner / purpose |
| --- | --- | --- |
| `%LOCALAPPDATA%\Strata` | `runs/framework-state/strata/desktop` | Strata desktop profile |
| `%LOCALAPPDATA%\ai.strata.desktop` | `runs/framework-state/strata/webview` | Strata WebView2 profile |
| `<user profile>\.strata` | `runs/framework-state/strata/home` | Strata agent home data |
| `<user profile>\.freehand` | `runs/framework-state/coding_agent/freehand/home` | FreeHand agent home data |
| `%APPDATA%\Goose` | `runs/framework-state/coding_agent/goose/desktop/roaming/Goose` | Goose Desktop app data |
| `%LOCALAPPDATA%\Goose` | `runs/framework-state/coding_agent/goose/desktop/local/Goose` | Goose Desktop local data |

Strata's profile links are checked by `python -m scripts.review.audit.windows.strata_profile` and
repaired with `--fix` or `bat/windows/manage/manage_strata_profile.bat --fix`. The Goose links are
created as NTFS directory junctions. Goose Desktop also receives `APPDATA`, `LOCALAPPDATA` and temp paths inside
its state directory.

The `pi` command is a Bun launcher under `runs/state/tools/bin`. the old npm global prefix and cache
are retired in `trash/`.

Bun fetches JavaScript packages from the npm registry by design, but installs and caches them inside
`<repo>`.

Codex Desktop was reverted because its Windows service locks `~/.codex`. Codex uses its isolated state
under `runs/framework-state/coding_agent/codex`. Environment-redirected stores, session counts and update
risks are in [harness and app state](HARNESS-STATE.md).

Other user-profile installs and runtimes are reported by
`python -m scripts.review.audit.windows.external_assets`.
