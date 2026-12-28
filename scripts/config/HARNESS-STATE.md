# Harness, app state and external pointers

Most coding harnesses default to a folder under the user profile. This checkout redirects them into
`<repo>/runs/...`, mostly with environment variables set by each launcher. Six fixed paths also use
NTFS directory junctions, listed below. Real session files are therefore inside `<repo>` and are not
covered by a OneDrive backup of the user profile.

## Where the state lives

| App | Vendor default | Actual state in this checkout | Mechanism | Update risk |
| --- | --- | --- | --- | --- |
| FreeHand | `~/.freehand`. Electron `%APPDATA%\Freehand` | FreeHand home: `runs/framework-state/coding_agent/freehand/home` | `<home>\.freehand` junction, `FREEHAND_HOME`, `APPDATA`, `LOCALAPPDATA` | Low for state. A source update can change the web patch anchor. The launcher re-applies it when it matches. |
| OpenCode | `~/.config/opencode`, `~/.local/share/opencode`, `%APPDATA%\opencode` | OpenCode state: `runs/framework-state/coding_agent/opencode` | `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME`, `APPDATA`, `LOCALAPPDATA` | Low. Starting the app outside the launcher writes to the default profile. `.opencode` project config is host-local. |
| Pi | `~/.pi/agent` | `runs/framework-state/coding_agent/pi/agent` | `PI_CODING_AGENT_DIR` | Low. The agent directory survives package updates. |
| Oppi | `~/.pi/agent` | `runs/framework-state/coding_agent/oppi/agent` or `oppi/web-agent` | `PI_CODING_AGENT_DIR`, pi-web environment | Low. Local `oppi/agent` appears at first CLI launch. Web uses `web-agent`. |
| Goose | `%APPDATA%\Block\goose\{config,data}`, `%APPDATA%\Goose`, `%LOCALAPPDATA%\Goose` | `runs/framework-state/coding_agent/goose` and `goose/desktop` | `GOOSE_PATH_ROOT`, `APPDATA`, `LOCALAPPDATA`, `TEMP` and two junctions | Medium. Installers and updates can replace the Goose junctions with real folders. Recheck them after major updates. |
| Codex | `~/.codex` | CLI config, hooks and skills at `runs/framework-state/coding_agent/codex/home` | `CODEX_HOME` on the launcher | Higher. Codex Desktop's service locks `~/.codex`, so its sessions stay in the home profile. Direct CLI launches without the launcher also use `~/.codex`. |
| Strata | `~/.strata`, `%LOCALAPPDATA%\Strata`, `%LOCALAPPDATA%\ai.strata.desktop` | `runs/framework-state/strata/{home,desktop,webview}` | Three junctions | Medium. A reinstall can replace a junction. `strata_profile --fix` audits and repairs them. |
| Paseo | `~/.paseo` | `runs/framework-state/coding_agent/paseo` | Launcher `--home` | Inactive. The daemon is stopped. |

## Standard layout

| Kind | Root |
| --- | --- |
| Per-harness state | `runs/framework-state/coding_agent/<harness>/` |
| Other framework state | `runs/framework-state/<component>/` |
| Shared tools and services | `runs/state/<component>/` |
| Workbench shared state | `runs/shared-state/` |

OpenCode moved from `runs/state/opencode` to `runs/framework-state/coding_agent/opencode` on 2026-12-26.
Every harness now keeps state under one root. `runs/state` holds shared tools and services, not harness sessions.

## External pointers into the workspace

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
risks are below and in the update risks.

Other user-profile installs and runtimes are reported by
`python -m scripts.review.audit.windows.external_assets`.


## Update risk

- Environment overrides survive application updates. Starting an app directly instead of its launcher uses the default profile and shows empty history.
- An installer or major update can replace a junction with a real folder. Strata has an automated check. Recheck Goose links after updates and recreate them if needed.
- Codex Desktop and its service are the main uncontained store. Codex CLI state is separate only when launched through this repository.
- The FreeHand web resume and prompt hook patches are applied by the launcher and build. An upstream rewrite of a patched handler stops the match, so verify mobile reconnect and the response reminder after FreeHand updates.
- Retired harness and Paseo state is left untouched.

## Backup implication

Back up `runs/framework-state` for harness sessions and `runs/state` for shared tools and services. Copying a
home junction or link alone does not create a separate backup because the real files remain inside
`<repo>`. The user-profile exception is Codex Desktop's `.codex`.
