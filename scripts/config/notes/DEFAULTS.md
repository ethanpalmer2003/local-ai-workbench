# Defaults

Every default has one owner in the repository. The local overlay overrides only local values. Paths,
environment names and the overlay layout live in [inputs](INPUTS.md) . The overlay is never tracked.

| Default | Repository owner | Overlay override |
| --- | --- | --- |
| Ports, modes, enable flags, timeouts | [launcher_base.py](../launcher_base.py) and [launcher_speech.py](../launcher_speech.py) | none |
| Default framework per model category | [shared/framework_defaults.py](../shared/framework_defaults.py) (llm-coding follows [default_stack.yaml](../shared/default_stack.yaml)) | none |
| Chat LLM, chat TTS model/instruction, video model | `KOBOLD_CHAT` and `default_videogen_model` in [launcher_profiles.py](../launcher_profiles.py) | `chat.llm`, `chat.tts.model`, `chat.tts.instruction` |
| Default speaker and default voice | [speaker_profiles.py](../speaker_profiles.py) and [local_overlay.py](../local_overlay.py) | `speakers.yaml` `default` |
| Image prompt, negative, sampler, size, seed, LoRAs | `SDCPP_PROXY_PROMPT` and `SDCPP_REQUEST_DEFAULTS` in [launcher_speech.py](../launcher_speech.py) | `image.prompt`, `image.prefix`, `image.suffix`, `image.loras` |
| AudioCpp native models and session options | [audiocpp/server.json](../speech/both/audiocpp/server.json) | none |
| Strata profile | [strata/](../strata/README.md) | none |
| Model identity, sources, restore selection | [models/catalog.json](../models/catalog.json) | `models.overlay.yaml` |
| Nonlocal coding-agent provider and model | `NONLOCAL_CODING_AGENT` in [coding_agent/clients.py](../coding_agent/clients.py) | none |
| ComfyUI paths and workflows | [comfyui/](../comfyui/README.md) | `video.prompt`, `video.negative` |
| Roots, component keys | [project_config.py](../project_config.py) | none |
| JS runtime and installs | Bun, npm fallback on failure ([npm.py](../../download/frameworks/js_installs.py), `runtime_cmd` in [clients.py](../coding_agent/clients.py)) | none |
| Python environment tooling | uv ([toolchains.py](../../download/frameworks/toolchains.py)) | none |

- A personal value goes in the overlay's `defaults.yaml`. Absence means the tracked default applies, so the same file works on any machine.
- A flag (`--model`, `--with-image`, `--config`) overrides one launch and never becomes configuration.
- Native JSON is edited directly. Python selects catalog ids and does not mirror native fields.

## Where a value lives

Three homes, picked by who covers the meaning rather than by file type:

- **Code constant** when the set is fixed and small, or when a second machine-readable copy would drift
  from the constant that enforces it. Adapter names are `hardware.DISCRETE_GPU`. Context sizes are
  `contexts.py`. Change the constant.
- **Data file** when rows carry their own per-row values no code can derive, so the file *is* the
  record: `models/catalog.json`, `shared/inference_engines.yaml`, `shared/deferred.yaml`.
- **Native config** when another program reads the file and would reject anything else:
  `audiocpp/server.json`, `strata/strata.json`, `coding_agent/pi/lens.json`,
  `comfyui/workflows/*.json`. Never convert these to another format.

YAML over JSON only when a human edits it by hand and a comment earns its place. A large array of
records stays JSON. One file per concept, not one per row. A new group of records joins the file that
already covers that concept. A concept with a different lifecycle or writer gets its own file.

The `orphan data` check warns about a config file no tracked reader names. It never deletes one, because
a folder a loader walks is legitimately unnamed.

Overlay keys and their guards: [local inputs](INPUTS.md).
