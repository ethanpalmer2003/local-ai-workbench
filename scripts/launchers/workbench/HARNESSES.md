# Harness browser gateways

The Harnesses tab lists every harness with Start local and Start nonlocal buttons. FreeHand and
OpenCode have browser interfaces behind token-gated gateway ports. Pi, Oppi, Goose and Codex have
no browser interface and open a console on the PC.

Start the workbench with `--host 0.0.0.0` so the phone can reach it, sign in once with the workbench
token, and open a harness link. Each browser harness keeps its loopback web server. The workbench
runs the gateway on the same host.

| Harness | Gateway | Loopback web server |
| --- | --- | --- |
| FreeHand | `http://<host>:5100/` | `freehand web --background`, address in `$FREEHAND_HOME/web.json` |
| OpenCode | `http://<host>:5101/` | `opencode serve` on `127.0.0.1:8766` |

Every gateway requires the workbench token on the connection. The gateway injects the upstream
FreeHand or OpenCode credential itself, so no per-harness token is needed. Start local routes a
harness through the local Qwen4 Strata service. Start nonlocal routes it through the configured
nonlocal provider. Paseo is not included and its daemon is left stopped.

Pi, Oppi, Goose and Codex have no browser interface. Their Start buttons open a local or nonlocal
console on the PC. Their clients are `scripts.launchers.strata.strata_pi` and
`scripts.launchers.coding_agent.nonlocal_agent`.

`GET /api/harnesses` returns the links, routes and states. `POST /api/harness` takes
`{"harness": "opencode", "action": "start_local"}` (also `start_nonlocal` or `stop`).
