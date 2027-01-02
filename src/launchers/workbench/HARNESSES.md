# Harness browser gateways

The Harnesses tab lists every harness marked active in the backend framework catalog with Start
local and Start nonlocal buttons. FreeHand, Pi and Oppi have browser interfaces behind
token-gated gateway ports. Codex has no browser interface and opens a console on the PC. Default
local and nonlocal picks live in `src/config/coding_agent/clients.py`.

Every row also has a Restart button, active while that harness is running.

Start the workbench with `--host 0.0.0.0` so another device on the local network can reach it, sign in once with the workbench
token, and open a harness link. Each browser harness keeps its loopback web server. The workbench
runs the gateway on the same host.

| Harness | Gateway | Loopback web server |
| --- | --- | --- |
| FreeHand | `http://<host>:5100/` | `freehand web --daemon` in its own transient systemd user service on Linux, `freehand web --background` on Windows. address in `$FREEHAND_HOME/web.json` |
| Pi | `http://<host>:5102/` | `pi-web` on Bun, web `127.0.0.1:8504`, sessiond `8506` |
| Oppi | `http://<host>:5103/` | `pi-web` on Bun with the Oppi extension, web `8505`, sessiond `8507` |

Workbench-started FreeHand stays up until **Stop**.

Upstream ports use framework defaults. gateway ports 5100 to 5103 are workbench-owned.

Every LAN gateway connection requires the workbench token. Loopback connections from this PC need none.
The gateway injects upstream credentials itself, so no per-harness token is needed. Start local routes a
harness through the default coding backend from the framework defaults (PolyStrata today). Start nonlocal
routes it through the configured nonlocal provider.

Pi and Oppi use `pi-web` installed under the tools runtime and run entirely on Bun. Their Start
buttons write the chosen provider and default model into the harness agent directory, then restart
the pi-web session daemon and web server.

Codex has no browser interface. Its Start button opens a local or nonlocal console on the PC
through `src.launchers.coding_local` and `src.launchers.coding_agent.nonlocal_agent`.

`GET /api/harnesses` returns the links, routes and states. `POST /api/harness` takes
`{"harness": "pi", "action": "start-local"}` (also `start-nonlocal`, `stop` or `restart`).
