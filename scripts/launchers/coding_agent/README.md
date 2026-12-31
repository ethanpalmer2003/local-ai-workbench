# Coding-agent launchers

## Launchers

- Local default backend: `python -m scripts.launchers.coding_local --client pi|oppi|codex` follows `DEFAULT_FRAMEWORKS["llm-coding"]` (PolyStrata today). `bat/windows/launch_strata_pi_agent.bat --client pi|oppi|codex` remains the explicit Strata route, and `bat/windows/launch_llamacpp_pi_agent.bat --client pi|oppi` runs against literal llama.cpp `qwen4`.
- Nonlocal coding agent: `bat/windows/launch_nonlocal_agent.bat --harness pi|oppi|codex|freehand` reads `NONLOCAL_PROVIDER` and its entry in `NONLOCAL_PROVIDERS` in [clients.py](../../config/coding_agent/clients.py), which carries the base URL, key names and model. FreeHand offers every provider in its picker. Codex and FreeHand keep state under `runs/framework-state/coding_agent/`. Codex asks for one-time hook trust via `/hooks`.
- FreeHand desktop: run `<repo>/python -m scripts.launchers.coding_agent.freehand` or point the desktop shortcut at that command. It writes the nonlocal route and `pre_bash` guard hook into the isolated `FREEHAND_HOME` and launches the managed Electron app under `frameworks/coding_agent/freehand/desktop/dist/win-unpacked/`. Startup window layout follows `freehand.window_mode`: `half` (default) uses the primary monitor's left half, `full` fills its work area.
- FreeHand compaction keeps the same session and summarizes older history only when the context reaches the model window edge. Local routes use their 131072-token window with no fixed threshold. Nonlocal routes use 1000000 with a 500000-token threshold for cost saving. Existing sessions keep their own saved settings until changed in Settings > Context.

## FreeHand web resume

The launcher patches the managed source checkout. Returning to the tab, restoring the page or coming back
online reloads the open session and event stream. A suspended mobile stream can no longer freeze the turn
timer. The build step applies the same patch.

## Updates and guards

- Codex CLI and FreeHand update through `update_frameworks` with the 3-day cooldown. Launchers prefer the managed copies under `frameworks/coding_agent/`. FreeHand Windows is built from its source checkout with `build_frameworks --build --only freehand`.
- Shared blockers and hook wiring: [harness guide](../../../harness/README.md). Leaderboard views for both default routes: [benchmarks](../../benchmarks/coding_agent/README.md).
