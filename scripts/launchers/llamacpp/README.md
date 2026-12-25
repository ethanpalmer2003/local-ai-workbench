# llama.cpp launchers

```text
<repo>/bat/windows/launch_llamacpp_pi_agent.bat
```

- Client variants: Pi (the local pick), Oppi and Goose (active local harnesses with `qwen4`), plus the deferred LittleCoder, Oh My Pi and NanoCoder ([deferred](../../config/shared/deferred.yaml)). `--client none` starts without a coding client.
- Backend-only module: `scripts.launchers.llamacpp.llamacpp`. `--probe` starts the chosen profile, sends one request, reports the reply and timings, and stops the server.
- Selection: `LLAMACPP_DEFAULT_BUILD`, `LLAMACPP_ACTIVE_CODING_AGENT_PROFILE`, `LLAMACPP_SERVICE` and `LLAMACPP_BUILDS`.
- One llama.cpp default serves every use: `LLAMACPP_DEFAULT_BUILD` (`vulkan`, the rolling build) is what coding, the embedding server and the Kobold no-model arm resolve through `llamacpp_build()`. `LLAMACPP_CODING_BUILD` and `LLAMACPP_EMBEDDINGS_BUILD` override it per use when one needs another build. `vulkan-stable` stays installed as the fallback, and `rocm-lemonade` and `hrx` stay selectable by name.
- Build IDs: `vulkan`, `vulkan-stable`, `rocm-lemonade`, `rocm-rdna`, `rdna-vulkan` and `hrx`. A name whose directory is missing refuses with a repair hint ([builds](../../config/llamacpp/BUILDS.md)). Unsloth's fork is retired: it existed for the repository-root Inkling layout and its DSpark drafter, and mainline now runs the `Mainline_Support` copy. Native paths come from the component map. Old selectors in historical results are not current aliases.

## Profiles supply model/context/speculation defaults

- Profiles supply model/context/speculation defaults over native INI. [Settings rationale](../../config/llamacpp/TUNING.md), [HRX](../../config/llamacpp/windows/HRX.md). The browser llama-ui with workspace speech: [llama-ui speech](SPEECH-UI.md).
- CLI overrides such as `--llama-cpp-build`, `--ini-profile`, client choice and startup options apply to a new server. Existing matching proxy reuse retains its settings.
- `launch_test_llm.bat` opens the shared `/test/` page with only the LLM stage enabled.
- The API proxy module uses public/internal ports from `LLAMACPP_SERVICE`. Health/model-list responses do not establish a loaded model.
- Existing service handling follows the [shared port policy](../shared/README.md).

## Shared readiness/restart/lifetime helpers handle

- Shared readiness/restart/lifetime helpers handle owned children. Launcher exit cleans up owned temporary resources.
- Coding clients use canonical `runs/framework-state/coding_agent/<client>/` homes. Pi settings/extensions originate in [config/coding_agent/pi](../../config/coding_agent/pi/README.md).
- Separate language practice: [ASR guide](../speech/asr/README.md). Shares installed runtimes/weights without changing the coding default.
- Benchmarks and live workflows remain opt-in. [test rules](../../tests/README.md).
