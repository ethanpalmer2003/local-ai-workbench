# External pointers into the workspace

Six NTFS directory junctions outside `<repo>` point into it. Their real files live under `<repo>`.
the outside path is only the fixed location an app expects. Keep these links and their targets
together when moving or restoring state.

| Outside pointer | Target inside `<repo>` | Owner / purpose |
| --- | --- | --- |
| `%LOCALAPPDATA%\Strata` | `runs/framework-state/strata/desktop` | Strata desktop profile |
| `%LOCALAPPDATA%\ai.strata.desktop` | `runs/framework-state/strata/webview` | Strata WebView2 profile |
| `<user profile>\.strata` | `runs/framework-state/strata/home` | Strata agent home data |
| `%APPDATA%\Goose` | `runs/framework-state/coding_agent/goose/desktop/roaming/Goose` | Goose Desktop app data |
| `%LOCALAPPDATA%\Goose` | `runs/framework-state/coding_agent/goose/desktop/local/Goose` | Goose Desktop local data |
| `%APPDATA%\npm\node_modules\@earendil-works\pi-coding-agent` | `frameworks/coding_agent/pi/node_modules/@earendil-works/pi-coding-agent` | global Pi shim package |

Strata's profile links are checked by `python -m scripts.review.audit.windows.strata_profile` and
repaired with `--fix` or `bat/windows/manage/manage_strata_profile.bat --fix`. The Goose links are
created as NTFS directory junctions. Goose Desktop also receives `APPDATA`, `LOCALAPPDATA` and temp paths inside
its state directory.

The global npm Pi link points at the repo Pi package. Codex Desktop was reverted because its Windows
service locks `~/.codex`. Codex uses its isolated state under
`runs/framework-state/coding_agent/codex`. Other user-profile installs and runtimes are reported by
`python -m scripts.review.audit.windows.external_assets`.
