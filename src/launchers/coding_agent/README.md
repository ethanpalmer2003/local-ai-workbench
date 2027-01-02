# Coding-agent launchers

## Launchers

- Local default backend: `launch_polystrata_agent.bat/.sh` or `python -m src.launchers.coding_local` follows `DEFAULT_FRAMEWORKS["llm-coding"]` (PolyStrata today) with the default coding harness. `launch_llamacpp_agent.bat/.sh` runs against literal llama.cpp `qwen4`. The explicit Strata route is `python -m src.launchers.strata.strata_pi`.
- Nonlocal coding agent: `launch_nonlocal_agent.bat/.sh --harness pi|oppi|codex|freehand` reads `NONLOCAL_PROVIDER` and its entry in `NONLOCAL_PROVIDERS` in [clients.py](../../config/coding_agent/clients.py), which carries the base URL, key names and model. FreeHand offers every provider in its picker. Codex and FreeHand keep state under `runs/framework-state/coding_agent/`. Codex asks for one-time hook trust via `/hooks`.
- FreeHand desktop: run `<repo>/python -m src.launchers.coding_agent.freehand` or point its shortcut at that
  command. The launcher writes the nonlocal route and guard hooks into the isolated `FREEHAND_HOME`, then
  launches the Electron app under `frameworks/coding_agent/freehand/desktop/dist/win-unpacked/`.
- It sets `FREEHAND_BIN` to the checkout's editable `.venv` CLI, so source hook patches run without rebuilding
  the packaged executable. Startup layout follows `freehand.window_mode`: `half` (default) uses the left half,
  `full` fills the work area.
- FreeHand compaction keeps the same session and summarizes older history only when the context reaches the model window edge. Local routes use their 131072-token window with no fixed threshold. Nonlocal routes use 1000000 with a 500000-token threshold for cost saving. Existing sessions keep their own saved settings until changed in Settings > Context.

## FreeHand web resume

The launcher patches the managed source checkout. Returning to the tab, restoring the page or coming back
online reloads the open session and event stream. A suspended mobile stream can no longer freeze the turn
timer. The build step applies the same patch.

## Updates and guards

- Codex CLI and FreeHand update through `update_frameworks` under the aged-adoption window in [adoption.py](../../config/shared/adoption.py). Launchers prefer the managed copies under `frameworks/coding_agent/`. FreeHand Windows is built from its source checkout with `build_frameworks --build --only freehand`. Linux has no FreeHand desktop build yet.
- Shared blockers and hook wiring: [harness guide](../../../harness/README.md). Leaderboard views for both default routes: [benchmarks](../../benchmarks/coding_agent/README.md).
