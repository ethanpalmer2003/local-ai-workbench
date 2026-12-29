# Backend proxies

- Principle: a proxy covers the public port and its backend moves to the next one, so a client URL never changes when a proxy is added.
- A proxy is a stand-in: same routes, JSON and streaming shape as the vendor server. What it adds is additive.

| Proxy | Public | Backend | Why it exists |
| --- | ---: | ---: | --- |
| [AudioCpp](speech/both/audiocpp/audiocpp_proxy.py) | 8888 | 8889 | Tone/text cleanup, voice cloning and streaming, backend switching, restart control |
| [sd.cpp](sdcpp/proxy.py) | 1234 | 1235 | Single UI/API door for the sd.cpp server plus backend lifecycle and restart control |
| [KoboldCpp Lite](koboldcpp/kobold_lite.py) | 5001 | 5002 | Serves the installed Lite page patched at request time: streaming audio, tone tags, external transcription and the no-model endpoint seed |
| [llama.cpp](llamacpp/llamacpp_proxy.py) | 9931 | 9932 | Lazy models: answers `/health` and `/v1/models` from every coding profile, unloads PolyStrata before loading a profile, swaps profiles when the request names another model, and unloads after idle so the VRAM comes back |

## PolyStrata uses its own lazy mode

- PolyStrata needs no extra proxy. [polystrata_lazy.py](polystrata_lazy.py) launches its server with `--lazy`, `--idle-unload`, `--switch-on-request` and a `--before-load` command that asks the llama.cpp proxy to unload its model. Workbench starts that listener with the llama.cpp proxy so harness connections always have a local endpoint to call. PolyStrata and llama.cpp therefore unload each other before a large coding model starts, leaving one large coding model loaded at a time.

## llama.cpp needs a proxy

- llama.cpp needs a proxy only for that lazy lifecycle and for answering discovery before a model exists. Its native API already streams, so run the server directly when the model should stay resident.
- A client points at the public port, never the backend. KoboldCpp's Text to Speech panel, with the OpenAI-compatible server chosen, takes `http://127.0.0.1:8888/v1/audio/speech`. That address serves a standalone AudioCpp server and the proxy alike, and through the proxy an unknown `model` or `voice` becomes the configured pair.
- Remote and mobile clients never point at 8888: a phone resolving loopback points at itself. Open the patched Lite page at `http://<lan-ip>:5001`, its speech requests post to the same origin, and the Lite server relays them to `127.0.0.1:8888`. The phone needs the same LAN and a firewall rule for the Lite port, never for 8888.
- Every origin keeps its own browser storage. That covers the patched page on 5001 and KoboldCpp's
  own page on 5002, times each host spelling (`localhost`, `127.0.0.1`, a LAN address, since the UI
  binds `0.0.0.0`).
- Lite keeps its settings and saved story in one IndexedDB database per origin, so another URL
  starts with defaults. Use the address the launcher opens, `http://localhost:5001`.

## KoboldCpp is the exception to the port order

- KoboldCpp is the exception to the port order: its server always serves its own page on the port it listens on, so the proxy takes the port above. The page on 5002 is API-only in practice: bound to `127.0.0.1`, unpatched, with its own storage.
- Backends keep their own settings. The pair of ports lives on the owning `*_SERVICE` entry in [launcher_base.py](../config/launcher_base.py) or [launcher_speech.py](../config/launcher_speech.py).
- A stack launcher (`python -m scripts.launchers.<stack>`) supervises until stopped: its process
  running is the healthy state, and its exit means the stack went down. Start it in the background,
  then read readiness from the ports, the health endpoint and `/v1/models`.
- Never wait on the job, and never behind a filter that buffers output. No gate can check this, so
  the rule is the guard.
- Start and stop the stack only through that entry point. It clears or refuses an occupied port and
  covers every child. An ad-hoc `launch_module` bypasses the port policy and leaves duplicates
  nobody tears down. Leaving the session: close the launcher's window, or run
  `python -m scripts.launchers.kill_all_services`.

## Harness ports

- Upstream harness ports follow framework defaults: pi-web 8504 (Oppi 8505), and FreeHand a free loopback port
  reported in `web.json`.
- Harness gateway listeners bind the LAN-facing side on workbench-owned ports from 5100 upward, next to
  the workbench at 5099, because upstream harness servers bind loopback only. The mapping lives only in
  [harness_defs.py](workbench/harness_defs.py).
