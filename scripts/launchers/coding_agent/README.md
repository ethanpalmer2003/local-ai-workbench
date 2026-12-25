# Coding-agent launchers

## Launchers

- Local Qwen4: `bat/windows/launch_strata_pi_agent.bat --client pi|oppi|goose` runs against Strata Qwen4 (default `pi`), and `bat/windows/launch_llamacpp_pi_agent.bat --client pi|oppi|goose` runs against literal llama.cpp `qwen4`.
- Nonlocal coding agent: `bat/windows/launch_nonlocal_agent.bat --harness goose|codex|opencode|freehand` uses `NONLOCAL_PROVIDER` and its provider entry in `NONLOCAL_PROVIDERS` in [clients.py](../../config/coding_agent/clients.py), which carries the provider's base URL, key env names and default model. FreeHand stores every provider as a saved connection and OpenCode configures the custom providers, so their pickers can switch providers. terminal harnesses use the selected route at launch. Goose, Codex and FreeHand keep isolated state under `runs/framework-state/coding_agent/`. Codex asks for one-time hook trust through `/hooks`. OpenCode and FreeHand use their desktop launchers and the route's key env list.
- OpenCode desktop: run `<repo>/python -m scripts.launchers.coding_agent.opencode` or point the desktop shortcut at that command. MCP servers in the live OpenCode config use the shared tool paths and the QMD data cache.
- FreeHand desktop: run `<repo>/python -m scripts.launchers.coding_agent.freehand` or point the desktop shortcut at that command. It writes the nonlocal route and `pre_bash` guard hook into the isolated `FREEHAND_HOME` and launches the managed Electron app under `frameworks/coding_agent/freehand/desktop/dist/win-unpacked/`.
- Paseo remote harness: `bat/windows/launch_paseo.bat` starts the PC daemon with relay enabled and prints the Android pairing QR or link. Goose, Codex and OpenCode route through the repository provider wrappers. The daemon also serves the web UI on its loopback address, so the same agent sessions are usable from a PC browser. Run `bat/windows/launch_paseo.bat pair` to reprint the QR. `status` and other Paseo CLI arguments pass through.

## Updates and guards

- OpenCode Desktop, Codex CLI and FreeHand update through `update_frameworks` with the 3-day cooldown. Launchers prefer the managed copies under `frameworks/coding_agent/`. FreeHand Windows is built from its source checkout with `build_frameworks --build --only freehand`.
- Shared blockers and hook wiring: [harness guide](../../../harness/README.md). Leaderboard views for both default routes: [benchmarks](../../benchmarks/coding_agent/README.md).
