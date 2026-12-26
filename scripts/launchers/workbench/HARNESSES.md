# Harness browser gateways

The Harnesses tab lists every harness with Start local and Start nonlocal buttons. FreeHand,
OpenCode, Pi and Oppi have browser interfaces behind token-gated gateway ports. Goose and Codex
have no browser interface. Goose opens Goose Desktop and Codex opens Codex Desktop on the PC. Oppi
is the default local harness. FreeHand is the default nonlocal harness.

Every row also has a Restart button, active while that harness is running.

Start the workbench with `--host 0.0.0.0` so the phone can reach it, sign in once with the workbench
token, and open a harness link. Each browser harness keeps its loopback web server. The workbench
runs the gateway on the same host.

| Harness | Gateway | Loopback web server |
| --- | --- | --- |
| FreeHand | `http://<host>:5100/` | `freehand web --background`, address in `$FREEHAND_HOME/web.json` |
| OpenCode | `http://<host>:5101/` | `opencode serve` on `127.0.0.1:8766` |
| Pi | `http://<host>:5102/` | `pi-web` on Bun, web `127.0.0.1:8504`, sessiond `8506` |
| Oppi | `http://<host>:5103/` | `pi-web` on Bun with the Oppi extension, web `8505`, sessiond `8507` |

Every gateway requires the workbench token on the connection. The gateway injects upstream
credentials itself, so no per-harness token is needed. Start local routes a harness through the
local Qwen4 Strata service. Start nonlocal routes it through the configured nonlocal provider.
Paseo is not included and its daemon is left stopped.

Pi and Oppi use `pi-web` installed under the tools runtime and run entirely on Bun. Their Start
buttons write the chosen provider and default model into the harness agent directory, then restart
the pi-web session daemon and web server.

Goose and Codex have no browser interface. Their Start buttons open Goose Desktop or Codex Desktop on
the PC. Codex Desktop stores its active route in `~/.codex/config.toml` and uses a command-backed key
helper.

`GET /api/harnesses` returns the links, routes and states. `POST /api/harness` takes
`{"harness": "opencode", "action": "start_local"}` (also `start_nonlocal`, `stop` or `restart`).
