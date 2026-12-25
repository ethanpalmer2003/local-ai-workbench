# Coding-agent launchers

## Launchers

- Local Qwen4: `bat/windows/launch_strata_pi_agent.bat --client pi|oppi|goose` runs against Strata Qwen4 (default `pi`), and `bat/windows/launch_llamacpp_pi_agent.bat --client pi|oppi|goose` runs against literal llama.cpp `qwen4`.
- Nonlocal coding agent: `bat/windows/launch_nonlocal_agent.bat --harness goose|codex|opencode` uses the provider and model in `NONLOCAL_CODING_AGENT` in [clients.py](../../config/coding_agent/clients.py). Goose and Codex keep isolated state under `runs/framework-state/coding_agent/`. Codex asks for one-time hook trust through `/hooks`. OpenCode uses its existing desktop launcher and `OPENROUTER_API_KEY` from the route's key env list.
- OpenCode desktop: run `<repo>/python -m scripts.launchers.coding_agent.opencode` or point the desktop shortcut at that command. MCP servers in the live OpenCode config use the shared tool paths and the QMD data cache.
- Paseo remote harness: `bat/windows/launch_paseo.bat` starts the PC daemon with relay enabled and prints the Android pairing QR or link. Goose, Codex and OpenCode route through the repository provider wrappers. The daemon also serves the web UI on its loopback address, so the same agent sessions are usable from a PC browser. Run `bat/windows/launch_paseo.bat pair` to reprint the QR. `status` and other Paseo CLI arguments pass through.

## Updates and guards

- OpenCode Desktop and Codex CLI update through `update_frameworks` with the 3-day cooldown. Launchers prefer the managed copies under `frameworks/coding_agent/`.
- Shared blockers and hook wiring: [harness guide](../../../harness/README.md). Leaderboard views for both default routes: [benchmarks](../../benchmarks/coding_agent/README.md).
