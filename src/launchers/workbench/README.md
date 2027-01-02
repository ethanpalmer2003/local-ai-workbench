# Workbench dashboard

- Local dashboard for services, models, GPU and RAM state, run evidence, logs, harnesses, non-local usage and links.
- The header reports the data volume mount state and shows `Mount data` when the configured volume is unmounted.
- Tabs in four rows: Control, Data, Reference and UI. Each row has at most five buttons.
  Data lists Data: Models and framework tests, Engines: LLM, Engines: Other and Evidence.
  Reference lists Docs, Taxonomy and Review.
- Every table sorts from headers and keeps a `Reset sorting` control. tables sharing a column schema share one sort state. The header memory-unit control switches every size between GiB and GB.
- Browser and token rules: [WORKBENCH.md](../../../.agents/rules/WORKBENCH.md).

## Launch

```text
python -m src.launchers.workbench
python -m src.launchers.workbench --no-browser
launch_workbench.bat/.sh
```

### Launch mode

The page uses `WORKBENCH` from [launcher_base.py](../../config/launcher_base.py). Its `launch_mode` is
`console` by default (one visible console with logs on Windows or a terminal on Linux) or `headless` (no console window, output
in `runs/temp/workbench-autostart.log`). Set the other mode with `workbench.launch_mode` in
`data/local_overlay/defaults.yaml`. Manual and logon launches follow it.

### Startup and bind

- Startup loads no model. It hosts eight in-process lazy listeners on both systems, proxy listeners AudioCpp, ComfyUI, KoboldCpp, llama.cpp, Open WebUI, PolyStrata and sd.cpp, plus the ASR gateway. They answer discovery and health without loading weights or starting a framework. a request starts the backend and an unavailable backend answers 503.
- The Listener column reports `active-proxy`/`inactive-proxy` for proxy listeners and `active`/`inactive` for built listeners. Framework cells are toggles: gray means stopped, green means running, and clicking starts or stops the framework backend. Listener cells are toggles: green by default, clicking turns the in-process listener off or back on. Model rows have Load and Unload buttons for the selected model.
- The first real request starts the requested framework. llama.cpp, PolyStrata and AudioCpp use their configured model startup, and closing the model terminal or idle time ends the model. Before either coding listener loads a model it unloads the other local coding model, leaving one large coding model loaded at a time.
- The default bind is loopback. `--host 0.0.0.0` serves the LAN too. Set `WORKBENCH_LAN_IP` in the environment or `data/.env` to override the detected PC LAN address. Loopback requests on this PC need no token. LAN requests require it. Token comes from `WORKBENCH_TOKEN`, otherwise it is generated into `data/.env`. the browser stores it in a cookie and localStorage, and `Remove token` clears both and reloads.
- For logon autostart, run `manage_workbench_autostart.bat/.sh` (both LAN-bound). `_off` removes it. Both pass `--no-browser` and route through `launch_runner`. the Linux unit uses `KillMode=control-group` so restarts stop the previous run's children.

## Tabs and actions

### Table behavior

- Harnesses and Links share one resource table. The runtime table carries Framework and Listener toggles
  plus model Load/Unload buttons. The Links table has a Framework toggle. Actions follow owned processes
  through `launch_all.service_launches()` and `stop_owned`. A service listening from another launcher is
  refused, not adopted.
- Frameworks and harnesses whose catalog `in_use` flag is off on this OS move into a closed
  Inactive folder when any row is running. When everything is inactive, all rows stay in one
  table.
  below the table. This covers AudioCpp and ComfyUI on Linux, or any inactive harness. The list comes from
  `framework_catalog.active_service_ids()`.

### Taxonomy

- Taxonomy renders the backend tree from [framework_taxonomy.py](../../config/shared/framework_taxonomy.py) for
  Windows and Linux together.
- The tree holds purpose defaults, framework states and catalog rows for LLM, speech, image and video engines.
  LLM engine active/inactive follows the engine status in
  [inference_engines.yaml](../../config/shared/inference_engines.yaml): only `working` is active.
  It keeps tools separate: chat interfaces such as KoboldCpp and Open WebUI, coding tools, benchmarks and
  review tools. It also lists harnesses and skipped rows with each target's reason.
- The view only draws backend nodes and badges. Grouping, default filtering and state labels come from the API.

### Stage eviction

- Every stage defaults to Load on first. Eviction order ranks the five service stages lightest to heaviest
  (ASR, TTS, Image, LLM, Video by default).
- Each stage covers its category family, so one priority applies to all of them. ASR covers ASR and
  multilingual ASR, TTS covers TTS and multilingual TTS, and LLM covers every LLM model category.
- A heavier requester can only evict heavier stages. LLM and Video keep clear of lighter residents and report
  an error when VRAM is insufficient.
### Models, engines and data

- Models shows catalog, package, install, estimate and measured VRAM rows. Image and video stages choose from configured models, including FLUX 3 Klein, Qwen-Image 2.1 and MiniMax H3. Harnesses lists each harness interface and gateway setup in [HARNESSES.md](HARNESSES.md).
- LLM engines lists every `llm` record from
  [inference_engines.yaml](../../config/shared/inference_engines.yaml) with installed from the engine folder's
  presence, plus stars, status, focus, MoE-optimized, targets, OS, builds and evidence. Rows group by RX 7800 XT
  support specificity.
- Other engines lists speech and media records from the same file grouped by ASR, TTS, Image and Video purpose
  with stars, status, repo, builds and evidence. Stars join from the unified repo map in `popularity.json`.
- Data lists current VRAM and RAM totals with the top consuming processes, marking Workbench listeners and models separately from other processes.
### Review, evidence and embedded pages

- Review counts files, classes and functions by file type and section. Evidence and Logs query configured run
  and log roots. Docs groups maintained Markdown and YAML into named categories, tags each Keep or Review,
  and lists merge candidates.
- Practice: Language, Test: Full stack, TTS: Compare and Settings: Model embed speech pages. TTS: Compare runs
  speech batches across selected models. Images has a Compare mode for multi-model image batches.
- Settings: Model in the topbar holds model choices and advanced TTS settings. Test: Full stack keeps only test
  settings.
- Routes and read models come from [routes.py](routes.py), [models_view.py](views/models_view.py), [service_view.py](views/service_view.py), [evidence_view.py](views/evidence_view.py) and [status_view.py](views/status_view.py). actions from [actions.py](actions.py), metadata from [ui_metadata.py](ui_metadata.py). The UI renders them without its handle copies.
