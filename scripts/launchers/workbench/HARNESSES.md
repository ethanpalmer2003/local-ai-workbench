# Harness browser gateways

The Harnesses tab lists each active harness browser interface and its phone address. Start the
workbench with `--host 0.0.0.0` so the phone can reach it, sign in once with the workbench token, and
open a harness link. Each harness keeps its loopback web server. the workbench runs a token-gated
gateway for it on the same host.

| Harness | Gateway | Loopback web server |
| --- | --- | --- |
| FreeHand | `http://<host>:5100/` | `freehand web --background`, address in `$FREEHAND_HOME/web.json` |
| OpenCode | `http://<host>:5101/` | `opencode serve` on `127.0.0.1:8766` |
| Paseo | `http://<host>:5102/` | Paseo daemon web UI on `127.0.0.1:6767` |

Every gateway requires the workbench token on the connection. The gateway injects the upstream
FreeHand or OpenCode credential itself, so no per-harness token is needed. A Start button starts
FreeHand in the background, runs OpenCode as an owned child or starts the Paseo daemon.

Pi, Oppi, Goose and Codex have no browser interface and are listed with their terminal or ACP route.

`GET /api/harnesses` returns the links and states. `POST /api/harness` takes
`{"harness": "opencode", "action": "start"}` (or `stop`).
