# llama.cpp launchers

```text
<repo>/bat/windows/launch_llamacpp_pi_agent.bat
```

- Client variants: Oppi (the local pick) and Pi, active local harnesses with `qwen4`. `--client none` starts without a coding client.
- Backend-only module: `scripts.launchers.llamacpp.llamacpp`. `--probe` starts the chosen profile, sends one request, reports the reply and timings, and stops the server.
- Selection: `LLAMACPP_DEFAULT_BUILD`, `LLAMACPP_ACTIVE_CODING_AGENT_PROFILE`, `LLAMACPP_SERVICE` and `LLAMACPP_BUILDS`.
- One llama.cpp default serves every use: `LLAMACPP_DEFAULT_BUILD` (`vulkan`, the rolling build) is what coding, the embedding server and the Kobold no-model arm resolve through `llamacpp_build()`. `LLAMACPP_CODING_BUILD` and `LLAMACPP_EMBEDDINGS_BUILD` override it per use when one needs another build. `vulkan-stable` stays installed as the fallback, and `rocm-lemonade` and `hrx` stay selectable by name.
- Build IDs: `vulkan`, `vulkan-stable`, `rocm-lemonade`, `rocm-rdna`, `rdna-vulkan` and `hrx`. A name whose directory is missing refuses with a repair hint ([builds](../../config/llamacpp/BUILDS.md)). Mainline runs the `Mainline_Support` copy. Retired fork builds are recorded in [RETIRED.md](../../../notes/RETIRED.md). Native paths come from the component map. Old selectors in historical results are not current aliases.

## Profiles supply model/context/speculation defaults

Profiles supply model/context/speculation defaults over native INI.
[Settings rationale](../../config/llamacpp/TUNING.md),
[HRX](../../config/llamacpp/windows/HRX.md). The browser llama-ui with workspace speech:
[llama-ui speech](SPEECH-UI.md).

- CLI overrides such as `--llama-cpp-build`, `--ini-profile`, client choice and startup options apply to a new server. Existing matching proxy reuse retains its settings.
- `launch_test_llm.bat` opens `/fullstacktest/` with only the LLM stage enabled.
- The API proxy module uses public/internal ports from `LLAMACPP_SERVICE` and stays hidden. It lists every distinct coding profile model id and selects the profile from the request `model`, unloading a different loaded profile first.
- Each started profile opens llama-server in a visible terminal, and closing that terminal ends the model. Before starting a profile it asks PolyStrata to unload its engine, and `POST /unload` waits for in-flight requests then stops llama-server.
- PolyStrata runs [unload_proxy.py](unload_proxy.py) before its own load so only one large coding model is loaded at a time. Health/model-list responses do not establish a loaded model. Workbench hosts the lazy listener in process instead of starting this proxy.

Existing service handling follows the [shared port policy](../shared/README.md).

## Shared readiness/restart/lifetime helpers handle

- Shared readiness/restart/lifetime helpers handle owned children. Launcher exit cleans up owned temporary resources.
- Coding clients use canonical `runs/framework-state/coding_agent/<client>/` homes. Pi settings/extensions originate in [config/coding_agent/pi](../../config/coding_agent/pi/README.md).
- Separate language practice: [ASR guide](../speech/asr/README.md). Shares installed runtimes/weights without changing the coding default.
- Benchmarks and live workflows remain opt-in. [test rules](../../tests/README.md).
