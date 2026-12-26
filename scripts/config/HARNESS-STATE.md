# Harness and app state locations

Most coding harnesses default to a folder under the user profile. This checkout redirects them into
`<repo>/runs/...`, mostly with environment variables set by each launcher. Six fixed paths also use
NTFS directory junctions, listed in [External pointers](EXTERNAL-POINTERS.md). Real session files are
therefore inside `<repo>` and are not covered by a OneDrive backup of the user profile.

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

## Session stores

Counts were measured on 2026-12-26. Files means files unless stated.

| Store | Location | Observed |
| --- | --- | --- |
| FreeHand | `runs/framework-state/coding_agent/freehand/home/sessions` | 1 session folder, 1,426 files total |
| OpenCode | `runs/framework-state/coding_agent/opencode/data/opencode/opencode.db` | 11 sessions, 10 v2 sessions, 32,089 messages |
| Pi | `runs/framework-state/coding_agent/pi/agent/sessions` | 54 JSONL session files |
| Oppi web | `runs/framework-state/coding_agent/oppi/web-agent/sessions` | 54 JSONL session files |
| Goose | `runs/framework-state/coding_agent/goose/data/sessions/sessions.db` | 1,485 session rows |
| Codex CLI | `runs/framework-state/coding_agent/codex/home` | Config, hooks and skills. No session directory yet. |
| Codex Desktop | `<home>\.codex\sessions` | 58 JSONL session files and 6 archived files |
| Strata | `runs/framework-state/strata/home/data` | Chats, agent data and workspaces, 29 files |
| Paseo | `runs/framework-state/coding_agent/paseo` | 21 files, inactive |

## Update risk

- Environment overrides survive application updates. Starting an app directly instead of its launcher uses the default profile and shows empty history.
- An installer or major update can replace a junction with a real folder. Strata has an automated check. Recheck Goose links after updates and recreate them if needed.
- Codex Desktop and its service are the main uncontained store. Codex CLI state is separate only when launched through this repository.
- The FreeHand web resume patch is applied by the launcher and build. An upstream rewrite of the patched handler stops the match, so verify the mobile reconnect fix after FreeHand updates.
- Retired harness and Paseo state is left untouched.

## Backup implication

Back up `runs/framework-state` for harness sessions and `runs/state` for shared tools and services. Copying a
home junction or link alone does not create a separate backup because the real files remain inside
`<repo>`. The user-profile exception is Codex Desktop's `.codex`.
