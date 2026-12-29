# Backend proxies

- A proxy covers the public port and moves its backend to the next port, so client URLs never change when a proxy is added.
- A proxy stands in for the vendor server. It keeps the same routes, JSON and streaming shape and adds lifecycle control.

| Proxy | Public | Backend | Why it exists |
| --- | ---: | ---: | --- |
| [AudioCpp](speech/both/audiocpp/audiocpp_proxy.py) | 8888 | 8889 | Tone/text cleanup, voice cloning and streaming, backend switching, restart control |
| [sd.cpp](sdcpp/proxy.py) | 1234 | 1235 | Single UI/API door for the sd.cpp server plus backend lifecycle and restart control |
| [KoboldCpp Lite](koboldcpp/kobold_lite.py) | 5001 | 5002 | Serves the installed Lite page patched at request time: streaming audio, tone tags, external transcription and the no-model endpoint seed |
| [PolyStrata](polystrata_proxy.py) | 8080 | 8081 | Lazy visible terminal: discovery comes from config, and the first real request opens PolyStrata in a visible terminal |
| [llama.cpp](llamacpp/llamacpp_proxy.py) | 9931 | 9932 | Lazy visible terminal: discovery lists every coding model, starts the requested model in a visible terminal, swaps profiles, and closes the terminal on unload or idle |

## Lazy model proxies

- Both proxies stay hidden. Each actual model opens a visible terminal. Closing it ends the model while the listener stays ready for the next request.
- The llama.cpp proxy lists every distinct coding model id and selects the profile from the request `model` field. It unloads PolyStrata first, and `POST /unload` waits for in-flight requests before closing llama-server.
- [polystrata_proxy.py](polystrata_proxy.py) covers 8080 and moves PolyStrata to 8081. The first real request opens [polystrata_lazy.py](polystrata_lazy.py) in a visible PolyStrata Qwen4 terminal. Unload and idle timeout close it, and the next request opens a new terminal.
- PolyStrata runs with `--lazy`, `--idle-unload`, `--switch-on-request` and a `--before-load` hook that asks llama.cpp to unload. llama.cpp asks PolyStrata to unload before starting a profile. Only one large coding model is loaded at a time.

## llama.cpp needs a proxy

- The proxy adds the lazy lifecycle and discovery before a model exists. llama.cpp already streams, so run it directly when the model should stay resident.
- A client points at the public port, never the backend. KoboldCpp's Text to Speech panel, with the OpenAI-compatible server chosen, takes `http://127.0.0.1:8888/v1/audio/speech`. A standalone AudioCpp server and the proxy both accept that address, and an unknown `model` or `voice` becomes the configured pair.
- Remote clients never point at 8888 because loopback is their own device. Open `http://<lan-ip>:5001`. Its speech posts stay same-origin and relay to `127.0.0.1:8888`. The phone needs that LAN and a firewall rule for 5001, never 8888.
- Every origin keeps its own browser storage. That covers the patched page on 5001 and KoboldCpp's page on 5002 across host spellings since the UI binds `0.0.0.0`.
- Lite keeps its settings and saved story in one IndexedDB database per origin. Use `http://localhost:5001`.

## KoboldCpp is the exception to the port order

- KoboldCpp serves its own page on the port it listens on, so the proxy takes the port above. The page on 5002 is API-only: bound to `127.0.0.1`, unpatched, with its own storage.
- Backends keep their own settings. The pair of ports lives on the owning `*_SERVICE` entry in [launcher_base.py](../config/launcher_base.py) or [launcher_speech.py](../config/launcher_speech.py).
- A stack launcher (`python -m scripts.launchers.<stack>`) supervises until stopped. Start it in the background, then read readiness from the ports, the health endpoint and `/v1/models`.
- Never wait on the job, and never behind a filter that buffers output.
- Start and stop the stack only through that entry point. It clears or refuses an occupied port and covers every child. An ad-hoc `launch_module` bypasses the port policy and leaves duplicates nobody tears down. Leaving the session: close the launcher's window, or run `python -m scripts.launchers.kill_all_services`.

## Harness ports

- Upstream harness ports follow framework defaults: pi-web 8504 (Oppi 8505), and FreeHand a free loopback port reported in `web.json`.
- Harness gateway listeners bind the LAN-facing side on workbench-owned ports from 5100 upward, next to the workbench at 5099. The mapping lives only in [harness_defs.py](workbench/harness_defs.py).
