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
| Harness and app state locations | [HARNESS-STATE.md](HARNESS-STATE.md) |
| AudioCpp native model/session options | [audiocpp/server.json](speech/both/audiocpp/server.json) |
| Framework update coverage | [framework_catalog.py](../download/frameworks/framework_catalog.py) |
| Documented version and source pins | [PINS.md](../../notes/PINS.md) |
| ComfyUI paths/workflows/node | [comfyui/](comfyui/README.md) |
| Device tuning decisions | `TUNING.md` per component: [comfyui](comfyui/TUNING.md), [sdcpp](sdcpp/TUNING.md), [llamacpp](llamacpp/TUNING.md), [strata](strata/TUNING.md), [images](images/TUNING.md) |

- One editable owner per setting. Native config is read directly when supported. Python selects catalog IDs and runtime overrides.
- Paths use `project_cfg.component(key)` `_DIR` values are `Path`, converted at CLI/JSON boundaries. Component prefix first. Service/client bindings use `_SERVICE`/`_CLIENT`.
- Source edits require restarting affected consumers. Preserve existing sessions until authorized to restart.

```text
python -m scripts.config.sync_configs
python -m scripts.config.sync_configs --only comfyui --apply
```

- Preview is read-only. Apply manages owned ComfyUI copies, preserving replaced files in trash. It does not install packages or restart servers.
- Pi package/extension synchronization is separate and may install/remove packages.
- Personal inputs are not in the repo: [local inputs](notes/INPUTS.md). Every default's owner and override: [defaults map](notes/DEFAULTS.md).
- [Generated files](notes/DERIVED-OUTPUTS.md) records startup derivations and required native copies.
- Historical configs/results are evidence, never editable defaults. Credentials stay out of Git/reports.

## Layout/docs guards, the full review and their commands

- Layout/docs guards, the full review and their commands: [checks](../../.agents/rules/CHECKS.md).

- Model registry: edit [models/catalog.json](models/catalog.json). The [models package](models/README.md) covers identity and layout. Import the package API. `models/ids.py` is generated. Storage group, category and runtime candidates are separate. Runtime candidates do not prove tested compatibility.
- Memory terms shared by engines (PLE, n-gram speculation and Engram): [model memory terms](notes/MODEL-MEMORY.md).
- Inspect, add or retire a model: `python -m scripts.tools.maintenance.model_admin where|add|remove ...` `remove --to NEW` replaces references and is the default, while `remove --delete-only --strip-references` removes standalone entries. `--apply` edits `catalog.json`, regenerates `ids.py`, rewrites active references and moves weights to trash. Strata native configs remain a manual boundary. Strata packs use `strata_pack_admin`.

## Notes

- [Images on demand](notes/IMAGE-ON-DEMAND.md)
- [Language practice](notes/LANGUAGE-PRACTICE.md)
- [Speech model languages](notes/MODEL-LANGUAGES.md)
- [Shared GPU policy](notes/SHARED-GPU.md)
- [Benchmark corpus](benchmarks/README.md): clips a language run speaks and hears, tracked at upstream `main`.

### External pointers

- [External pointers into the workspace](EXTERNAL-POINTERS.md) lists every user-profile junction that targets `<repo>`.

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
