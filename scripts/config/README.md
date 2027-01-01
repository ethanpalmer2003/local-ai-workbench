# Configuration ownership

| Setting | Owner |
| --- | --- |
| Roots, component keys, native-layout overrides | [project_config.py](project_config.py) |
| Model identity, source, destination, restore selection | [models/](models/__init__.py) |
| Active service/client/model defaults | [launcher_base.py](launcher_base.py), [launcher_profiles.py](launcher_profiles.py), [launcher_speech.py](launcher_speech.py) |
| llama.cpp profiles / native INI | [profiles](llamacpp/profiles.py), [llamacpp/](llamacpp/) |
| Pi packages/extensions/environment | [coding_agent/pi/](coding_agent/pi/README.md) |
| Shared MCP servers and harness skill copies | [coding_agent/mcp.py](coding_agent/mcp.py), [coding_agent/skills.py](coding_agent/skills.py) |
| Hook timing thresholds | [shared/hook_timing.yaml](shared/hook_timing.yaml) |
| Harness, app state and external pointers | [HARNESS-STATE.md](HARNESS-STATE.md) |
| AudioCpp native model/session options | [audiocpp/server.json](speech/both/audiocpp/server.json) |
| Framework update coverage | [framework_catalog.py](../download/frameworks/framework_catalog.py) |
| Tools deactivated from routine updates while kept for reinstall | [shared/deactivated.yaml](shared/deactivated.yaml) |
| Documented version and source pins | [PINS.md](../../notes/PINS.md) |
| ComfyUI paths/workflows/node | [comfyui/](comfyui/README.md) |
| Device tuning decisions | `TUNING.md` per component: [comfyui](comfyui/TUNING.md), [sdcpp](sdcpp/TUNING.md), [llamacpp](llamacpp/TUNING.md), [strata](strata/TUNING.md), [images](notes/IMAGE-TUNING.md) |

- One editable owner per setting. Native config is read directly when supported. Python selects catalog IDs and runtime overrides.
- Paths use `project_cfg.component(key)` `_DIR` values are `Path`, converted at CLI/JSON boundaries. Component prefix first. Service/client bindings use `_SERVICE`/`_CLIENT`.
- Source edits require restarting affected consumers. Preserve existing sessions until authorized to restart.

```text
python -m scripts.config.sync_configs
python -m scripts.config.sync_configs --only comfyui --apply
```

- Preview is read-only. Apply manages owned ComfyUI copies, preserving replaced files in trash. It does not install packages or restart servers.
- Pi package/extension synchronization is separate and may install/remove packages.
- Personal inputs are not in the repo: [local inputs](notes/INPUTS.md). Defaults owners and overlay overrides: [defaults](#defaults-and-overlay).
- [Generated files](notes/DERIVED-OUTPUTS.md) records startup derivations and required native copies.
- Historical configs/results are evidence, never editable defaults. Credentials stay out of Git/reports.

## Layout/docs guards, the full review and their commands

- Layout/docs guards, the full review and their commands: [checks](../../.agents/rules/CHECKS.md).

- Model registry: edit [models/catalog.json](models/catalog.json). The [models package](models/README.md) covers identity and layout. Import the package API. `models/ids.py` is generated. Storage group, category and runtime candidates are separate. Runtime candidates do not prove tested compatibility.
- Memory terms shared by engines (PLE, n-gram speculation and Engram): [model memory terms](notes/MODEL-MEMORY.md).
- Retire a framework from routine updates while keeping explicit reinstall and archiving installed paths: `python -m scripts.tools.maintenance.framework_admin retire KEY --reason TEXT --apply` (`--other-root PATH` covers a second checkout).
- Inspect, add or retire a model: `python -m scripts.tools.maintenance.model_admin where|add|remove ...` `remove --to NEW` replaces references and is the default, while `remove --delete-only --strip-references` removes standalone entries. `--apply` edits `catalog.json`, regenerates `ids.py`, rewrites active references and moves weights to trash. Strata native configs remain a manual boundary. Strata packs use `strata_pack_admin`.

## Notes

- [Images on demand](notes/IMAGE-ON-DEMAND.md)
- [Language-Practice](notes/LANGUAGE-PRACTICE.md)
- [Speech model languages](notes/GENERATED-LANGUAGE-MATRIX.md)
- [Shared GPU policy](notes/SHARED-GPU.md)
- [Benchmark corpus](benchmarks/README.md): clips a language run speaks and hears, tracked at upstream `main`.


## Defaults and overlay

Every default has one owner in the repository. The local overlay overrides only local values. Paths,
environment names and the overlay layout live in [inputs](notes/INPUTS.md) . The overlay is never tracked.

| Default | Repository owner | Overlay override |
| --- | --- | --- |
| Ports, modes, enable flags, timeouts | [launcher_base.py](launcher_base.py) and [launcher_speech.py](launcher_speech.py) | none |
| Default framework per model category | [shared/framework_defaults.py](shared/framework_defaults.py) (llm-coding follows [default_stack.yaml](shared/default_stack.yaml)) | none |
| Purpose tree, framework purposes, purpose groups for catalog tools, active states and defaults per OS | [shared/framework_taxonomy.py](shared/framework_taxonomy.py) (`FAMILY_TITLES`, `PURPOSE_TREE`, `PURPOSE_TITLES`, `ENGINE_GROUPS`, `tool_groups()` and `group_leaves()` are the one grouping; /api/taxonomy renders it); [framework_defaults.py](shared/framework_defaults.py) reads it for this OS (llm-coding follows [default_stack.yaml](shared/default_stack.yaml)) | none |
| Chat LLM, chat TTS model/instruction, video model | `KOBOLD_CHAT` and `default_videogen_model` in [launcher_profiles.py](launcher_profiles.py) | `chat.llm`, `chat.tts.model`, `chat.tts.instruction` |
| Default speaker and default voice | [speaker_profiles.py](speaker_profiles.py) and [local_overlay.py](local_overlay.py) | `speakers.yaml` `default` |
| Image prompt, negative, sampler, size, seed, LoRAs | `SDCPP_PROXY_PROMPT` and `SDCPP_REQUEST_DEFAULTS` in [launcher_speech.py](launcher_speech.py) | `image.prompt`, `image.prefix`, `image.suffix`, `image.loras` |
| AudioCpp native models and session options | [audiocpp/server.json](speech/both/audiocpp/server.json) | none |
| Strata profile | [strata/](strata/README.md) | none |
| Model identity, sources, restore selection | [models/catalog.json](models/catalog.json) | `models.overlay.yaml` |
| Nonlocal coding-agent provider and model | `NONLOCAL_CODING_AGENT` in [coding_agent/clients.py](coding_agent/clients.py) | none |
| ComfyUI paths and workflows | [comfyui/](comfyui/README.md) | `video.prompt`, `video.negative` |
| Roots, component keys | [project_config.py](project_config.py) | none |
| JS runtime and installs | Bun, npm fallback on failure ([npm.py](../download/frameworks/js_installs.py), `runtime_cmd` in [clients.py](coding_agent/clients.py)) | none |
| Python environment tooling | uv ([toolchains.py](../download/frameworks/toolchains.py)) | none |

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

Overlay keys and their guards: [local inputs](notes/INPUTS.md).


## Workflow defaults

- Each workflow's default speech stack is one named profile in [launcher_profiles.py](launcher_profiles.py).
  `KOBOLD_CHAT` covers KoboldCpp, Gemma E4B chat from the tracked catalog, or the heavier weights the
  overlay's `chat.llm` names, with Breeze TTS using the overlay voice when configured and no external ASR.
- `LANGUAGE_PRACTICE` covers Gemma chat, Supertonic TTS without cloning and AudioCpp ASR. Service
  settings and the `chat_models`/`practice_models` defaults read these profiles. Model-specific voice
  defaults come from [audiocpp/server.json](speech/both/audiocpp/server.json). Do not inline the values
  or derive one default from another.
- Model ids live in separate namespaces: registry catalog labels (`models.MODELS[].label`, the canonical download/selection id), AudioCpp native ids (`audiocpp/server.json`, the request `model`), and KoboldCpp keys (`KOBOLDCPP_MODELS`). A profile field holds the id its workflow's layer uses `framework` names the namespace. Prefer one shared canonical id where the same model appears on several surfaces.
- Delivery default for every surface is streaming then chunked then whole, each surface passing only the modes its framework supports, with per-model overrides in `runs/shared-state/shared/speech_delivery.json`.
- Local service credentials live in `data/.env`. The KoboldCpp admin password reaches the launcher from there as `--adminpassword`, and the tracked config keeps the field empty.
