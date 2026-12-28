# Coding-agent launchers

## Launchers

- Local default backend: `python -m scripts.launchers.coding_local --client pi|oppi|goose|codex` follows `DEFAULT_FRAMEWORKS["llm-coding"]` (PolyStrata today). `bat/windows/launch_strata_pi_agent.bat --client pi|oppi|goose` remains the explicit Strata route, and `bat/windows/launch_llamacpp_pi_agent.bat --client pi|oppi|goose` runs against literal llama.cpp `qwen4`.
- Nonlocal coding agent: `bat/windows/launch_nonlocal_agent.bat --harness pi|oppi|goose|codex|opencode|freehand` reads `NONLOCAL_PROVIDER` and its entry in `NONLOCAL_PROVIDERS` in [clients.py](../../config/coding_agent/clients.py), which carries the base URL, key names and model. FreeHand and OpenCode also offer every provider in their pickers. Goose, Codex and FreeHand keep state under `runs/framework-state/coding_agent/`. Codex asks for one-time hook trust via `/hooks`.
- OpenCode desktop: run `<repo>/python -m scripts.launchers.coding_agent.opencode` or point the desktop shortcut at that command. Shared MCP servers (`graphify`, `qmd`) and skill copies come from `scripts/config/coding_agent/mcp.py` and `skills.py` for every MCP-capable harness.
- FreeHand desktop: run `<repo>/python -m scripts.launchers.coding_agent.freehand` or point the desktop shortcut at that command. It writes the nonlocal route and `pre_bash` guard hook into the isolated `FREEHAND_HOME` and launches the managed Electron app under `frameworks/coding_agent/freehand/desktop/dist/win-unpacked/`.
- Paseo remote harness: `bat/windows/launch_paseo.bat` starts the PC daemon with relay enabled and prints the Android pairing QR or link. Goose, Codex and OpenCode route through the repository provider wrappers. The daemon also serves the web UI on loopback, so the same sessions are usable from a PC browser. Run `bat/windows/launch_paseo.bat pair` to reprint the QR. `status` and other Paseo CLI arguments pass through.

## FreeHand web resume

The launcher patches the managed source checkout. Returning to the tab, restoring the page or coming back
online reloads the open session and event stream. A suspended mobile stream can no longer freeze the turn
timer. The build step applies the same patch.

## Updates and guards

- OpenCode Desktop, Codex CLI and FreeHand update through `update_frameworks` with the 3-day cooldown. Launchers prefer the managed copies under `frameworks/coding_agent/`. FreeHand Windows is built from its source checkout with `build_frameworks --build --only freehand`.
- Shared blockers and hook wiring: [harness guide](../../../harness/README.md). Leaderboard views for both default routes: [benchmarks](../../benchmarks/coding_agent/README.md).
