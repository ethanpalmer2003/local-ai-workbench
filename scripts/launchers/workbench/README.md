# Workbench dashboard

- Local dashboard for the configured workspace: services, catalog models, GPU state, recent run
  evidence, bounded log tails and explicit service/model actions.
- Every table sorts from its headers and has a `Reset sorting` control.
- Model estimates are framework-agnostic weights estimates.
- Models also lists measured process, load and adapter peak VRAM.

```text
python -m scripts.launchers.workbench
python -m scripts.launchers.workbench --no-browser
bat/windows/browser/launch_workbench.bat
```

- The page is served on `WORKBENCH` in [launcher_base.py](../../config/launcher_base.py) . Windows shows a console. re-running reports its URL.
- Startup loads no model and starts no service.
- The default bind is loopback. `--host 0.0.0.0` serves the LAN too.
- The token gates every route on loopback and LAN except public `/practice`. `/fullstacktest/`, `/comparison/`, `/speechsettings/` and all other speech workspace routes need it.

## Only public language-practice speech

- Without the token the root shows a prompt once, saved in a cookie and localStorage.
- `WORKBENCH_TOKEN` env wins, otherwise a token is generated into `data/.env` .
- `Remove token` clears the saved browser token and its cookie, then reloads to the gate.

For an always-on dashboard, register logon autostart once with
`bat/windows/manage/manage_workbench_autostart.bat` (`.sh` on Linux, both LAN-bound). Remove it with the
`_off` pair. The Services page shows active services, load hints, multistart checkboxes and per-service controls.


## Harnesses

The Harnesses tab lists each harness browser interface and local network gateway. setup is in
[HARNESSES.md](HARNESSES.md). The Non-local tab lists each nonlocal provider key with its usage percentage.

## Routes

| Route | Answer |
| --- | --- |
| `/api/status` | GPU snapshot, service rows, model counts and five recent runs |
| `/api/models` | merged package rows, unmerged catalog entries and modifiers with install state, size, framework-agnostic estimate, measured VRAM peaks per framework and stage, category, files and notes |
| `/api/services` | default endpoints with model-catalog categories, readiness, listener and PID |
| `/api/actions` | owned processes, PIDs and the actions each service supports |
| `POST /api/action` | one action: `{"service": "...", "action": "start"}` |
| `/api/nonlocal-usage` | percentage usage for every nonlocal provider key |
| `POST /api/memory-unit` | persist the global memory unit `{"unit": "GiB"}` or `{"unit": "GB"}` |
| `POST /api/start-many` | start several managed services in order: `{"services": ["...", "..."]}` |
| `/api/runs` | newest run folders under the configured evidence roots, optionally filtered by `?view=images` or `?view=video` |
| `/api/output-images?folder=...` | output image files in one images folder, plus every navigable folder |
| `/api/output-image-info?path=...` | one output image row plus its stored generation metadata |
| `/api/output-image?path=...` | the contained output image file itself |
| `POST /api/generate-image` | forward generation to the proxy and save under my-images |

### POST /api/image-file-info | metadata

| Route | Answer |
| --- | --- |
| `POST /api/image-file-info` | metadata read from one uploaded image file |
| `/api/logs` | recent files under the log and generated roots |
| `/api/log-tail?path=...&lines=...` | bounded tail of one allowlisted file |
| `/api/health` | process liveness (token-gated) |
| `/api/ui` | stage labels and models, combinations, launch commands, gateway links and UI routes |
| `/api/speech-models` | hosted speech workspace model catalog (token-gated) |
| `/api/speech-lifecycle` | hosted speech workspace stage snapshot (token-gated) |
| `POST /api/speech-stage` | set one speech stage mode `{"stage": "tts", "mode": "preload"}` or eviction order `{"order": ["videogen", "image", "asr", "tts", "llm"]}` from evicted first to kept longest (token-gated) |
| `POST /api/speech-combination` | select one combination's model picks without loading stages: `{"combination": "llm_tts"}` (token-gated) |
| `POST /api/speech-load-combination` | apply one combination's stage modes and preload its labeled stages: `{"combination": "llm_tts"}` (token-gated) |
| `POST /api/speech-default` | reset model picks to the plain workbench defaults (token-gated) |
| `POST /api/token/clear` | clear the browser workbench token cookie |

## Actions

Start and stop follow ownership. The workbench starts a service as its child through
`launch_all.service_launches()`, waits for readiness, and stops it with `stop_owned`. A service already
listening from a batch or another launcher is never adopted or stopped. Start refuses it and stop reports
that it is not owned.

Load and unload go to the service that covers the model:

| Service | Load | Unload |
| --- | --- | --- |
| `audiocpp` | `POST /v1/models/load` on the internal port | `POST /v1/models/unload` |
| `sdcpp` | proxy warmup request for the configured checkpoint | `POST /sdcpp/v1/models/unload` |
| `llamacpp` | not exposed. The raw server covers its model | stop the service |

- PolyStrata and ComfyUI are not managed here.
- Services lists each category's default framework.
- ASR, TTS and LLM model picks live in the header beside each stage mode: Preload, Load on first,
  Per request, Evictable, or Unloaded.
- Unloaded unloads and refuses requests, while Preload loads now and stays resident.
- Load on first stays unloaded until a request needs it, then stays resident.

### Per request loads for

- Per request loads for one request and unloads after it.
- Evictable loads on first request and stays resident until another stage needs room.
- Video defaults to Unloaded.

- A header Eviction order popover lists stages from evicted first to kept longest with Up and Down
  buttons.
- Earlier stages unload first.
- Known VRAM starts from model files and GGUF metadata. Measured adapter deltas replace it after a
  successful load.
- A load first frees evictable idle stages when free VRAM is short.
- It then evicts the lowest-priority idle evictable resident and retries if it still fails.

- Model settings holds the combination select, which applies on selection. Default resets picks.
- Selecting a combination applies its picks and stage modes, releasing stages it excludes.
- Combination names mark Load on first stages unmarked and Evictable stages with the `evictable`
  label.
- The `preload` tag marks stages that Load combination preloads.
- Tabs keep Default combination.

Model settings opens stage controls. Speech settings opens its panel. Both sit first row.

Image and video use the Images route and backend.

Default services appear even when disabled and start on demand.

Actions run one request at a time. a concurrent request is refused. Batches start sequentially in
request order. one failure is reported per service without stopping the rest.

## Boundaries

- The UI reads existing owners: `model_cfg`, [launcher_base.py](../../config/launcher_base.py),
  [launcher_profiles.py](../../config/launcher_profiles.py), [launcher_speech.py](../../config/launcher_speech.py),
  `launch_util`, `gpu_memory`, `cleanup` and the log/generated roots. Backend-owned labels and routes
  come from `/api/ui` and `/api/runs`.
- No arbitrary path or command is accepted. Log reads resolve under the allowlisted roots. The action
  route names a configured service and a fixed verb.
- `POST /api/action` requires `application/json`, stays under 4096 bytes and refuses a foreign `Origin`.
- `/fullstacktest/` stays the private owner of full stack requests and measurements. The workbench
  serves the UI from `ui/speech` and embeds it in the Full stack test tab. Header toggles control active TTS
  and LLM. One Image button cycles Off, User and LLM response for normal requests.
- Media settings stay in Speech settings. A speaker selector links clone voices to private overlay
  descriptions and installed image LoRAs.

### Comparison

- The Comparison tab embeds `/comparison/`. Model picks, combinations, stage modes and load/unload live in Model settings. Speech settings
  embeds only its control panel.
- Static ES modules, no build or package manager. root `tsconfig.json` checks it with `checkJs`.
