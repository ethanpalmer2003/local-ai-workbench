# Repository tools

Small one-shot tools, grouped by the job they do. Each runs from `<repo>` as
`python -m scripts.tools.<group>.<module>`. The runners other roles call directly stay at this root.

## maintenance/

- `cleanup.py` moves superseded run evidence to trash. Benchmarks outweigh fast suite runs. Cited
  run ids are never touched. `--keep`/`--older-than` override the class. `--state`
  prunes regenerable state, and `--empty-trash DAYS` is the explicit door. The gate runs it after
  each run.
- `framework_admin.py` lists a component's tools, models, source and installs. previews or applies removal.
- `model_admin.py` resolves a catalog model to every reference and source mention. A dry run is the
  default:
  - `rename OLD NEW` and `promote LABEL` rewrite catalog and ids. weights stay put.
  - `remove --to NEW` replaces references. `remove --delete-only --strip-references`
    deletes standalone label/path lines and reports the rest.
  - `--apply` edits the catalog, regenerates `ids.py`, rewrites runtime/config references
    (add `--include-docs`/`--include-tests` for docs/tests), and moves weights to `<repo>/trash`,
    pruned after two days.

### A component's native configs

  - A component's native configs are a manual boundary.
  - `strata_pack_admin.py` retires a Strata pack and rebuilds an MTP drafter (`mtp-check`,
    `refresh`).
  - `digests --apply` records a missing `sha256` from the Hub's LFS digest, only where the installed
    file hashes to it. Mismatches are reported, not blessed.
- `rename_path.py` moves one tracked file or folder and repoints its references. `--move OLD=NEW`
  previews the count and files. `--apply` with the consent flag runs `git mv` and rewrites every
  path, dotted module name and import spelling in Markdown, Python, batch, YAML and JSON.
- `rewrite_model_paths.py OLD=NEW` rewrites config paths. `--apply` writes.
- It ends with `[WARN]` for what it could not reach. A bare basename rewrites beside the moved file
  when unique. Import syntax belongs to `rewrite_imports.py`.

### rewrite_imports.py is the one

- `rewrite_imports.py` is the one owner of module-path rewriting. `rewrite_source` repoints imports and dotted names of one Python source. `rewrite_dotted` does the same for any text. The CLI applies explicit dotted mappings across a tree without moving a file.
- `python_upgrade.py` asks uv whether the dependencies resolve for another interpreter `--install` proves the wheels in a scratch copy of the project.
- `state_cleanup.py` prunes regenerable state with broad folder rules: everything under `runs/temp`
  older than `--days` (default 7), `runs/shared-state/cache` entries and framework compiler caches
  past `--cache-days` (default 30), and run logs past `--log-days` (default 30). `--temp` prunes only
  temp entries and runs from the post-commit hook. `--dry-run` previews.
- Temp entries include scratch, downloads, launch files, test runs and `_MEI*` directories under one
  age rule. Prunable classes: `cache`, `logs`, `temp`. The rest is application data.

## diagnostics/

- `low_integrity.py` checks the low integrity label in Python, reporting only unless `--fix` `local_work.py` lists the saved HRX fixes, patches and local-only commits `strata_profile.py` keeps Strata's profile folders as junctions into `runs/framework-state/strata`. `locate_files.py` lists suffixes under model and framework roots by `--depth` or `--max-files`.
- `fix_low_integrity.ps1` repairs a Low mandatory integrity label, which crashes Electron apps at launch while the DACL still looks permissive. `-Mode Check` reports only. The cause is in [ELECTRON-LOW-INTEGRITY-CRASH.md](../../.agents/skills/custom/windows/electron-blank-window/SKILL.md).
- `rocm_inventory.py` lists every ROCm install (AMD folder, data runtime, framework `rocm` folders, AudioCpp additions) with kind, version, size, PATH state and consumer. `--json`, `--no-sizes`. `trash_inventory.py` lists what trash holds, its source and deletion day.

## reporting/

- `capability_matrix.py` regenerates `GENERATED-CAPABILITY-MATRIX.md` from recorded run evidence.
  It carries each long opt-in check's last run, numbers, and report link. It warns (`[WARN]`) when a
  recorded build, weight or corpus no longer matches what is installed.
- A row is judged only when its report carries provenance from `reporting.record_inputs`. `[defer]`
  marks parked work, `--check` lists reruns needed, and `--verify` fails on a stale page.
- `default_stack.py` renders `GENERATED-DEFAULT-STACK.md` from `default_stack.yaml`.
- `language_matrix.py` renders `GENERATED-LANGUAGE-MATRIX.md` from `model_languages.json`: declared support, every ASR and TTS checkpoint against practice languages, unknown left unknown. A tracked input lets the test fail on staleness, unlike the capability matrix, whose untracked evidence makes re-rendering a decision.
- `asr_engines.py` renders the generated ASR engine inventory from the startup list, file profiles and coverage ledger.

### yaml_table.py prints a YAML

- `yaml_table.py` prints a YAML list of mappings as a table without a generated page: parked work, the local overlay, voice sources. `--columns` picks and orders keys, `--markdown` emits a GitHub table, and column order is the order the records introduce their keys.
- `scripts.review.registries.codecharta` writes `runs/shared-state/generated/shared/codecharta/cc.json`
  for the CodeCharta app in `frameworks/benchmarks/codecharta`. The map is display only:
  `max_complexity_per_function` comes from `ruff check --select C901`, while `complexity` and
  `logic_complexity` count the same nodes locally for file heat.
- Each Python file also carries `loc`, `rloc`, `comment_lines`, `number_of_functions`, `long_method`,
  `long_parameter_list`, `excessive_comments` and `comment_ratio`. Nothing reads the smell metrics as
  a judgment. `--local-complexity` uses its own walk instead of ruff. It also writes `incoming`
  and one edge per tracked import for the tree and dependency views.
  `bat/windows/checks/review_codecharta.bat` runs it.
- `model_memory.py` estimates SSD, VRAM and RAM for dense, MoE (`--n-cpu-moe`), PLE/Engram (`--table`, `--table-placement`) GGUFs. `--main-gb`, `--table-gb`, `--context` and `--kv-bytes` size inputs. `--future` lists models.
- `model_support.py` answers "which engines here are configured for this model": catalog entries,
  llama.cpp profiles, Strata configs and Loom cards that name it, with whether each referenced file
  exists. `python -m scripts.tools.reporting.model_support qwen4`. An empty answer means nothing is
  configured, not that an engine cannot run it.

### gguf PATH checks a

- `--gguf PATH` checks a GGUF's architecture against the installed llama.cpp build's
  `LLM_ARCH_NAMES`, and `--list` prints that list. `--fit PATH` prints the `n-cpu-moe` rows that leave
  `--vram-gb` minus `--headroom-gb` on the GPU.
- `sample_code.py` writes one review sample. It holds a module in full. Definitions it calls from
  other owners copy in under one header per owner. A footer names what was copied and what is
  still needed. `--include FILE:NAME`, `--title`.

## input/

- `get_tts_voices.py`, `split_from_csv.py`, `tune_silence.py`.

## Runners

- `probe_runner.py` runs a module, or one scratch `.py` via `--script PATH`, under a deadline killed past budget (exit 124). Budgets: smoke 90 s, probe 300 s, benchmark 900 s. `--category`/`--deadline` override. Arguments after `--` pass through.
- `land.py` stages, commits through the scoped hooks, and pushes. `bat/windows/land.bat -m "message"` wraps it.
- `push_schedule.py` covers the periodic whole-tree pre-push gate and suite window.
- `refresh_index.py` rebuilds the code indexes: call graph inline, graphify detached behind a lock and skipped for a docs-only commit, exit codes reported. `--labels` names graph communities from the folder taxonomy, then regenerates the report and wiki. Costs: [code search](../../.agents/rules/CODE-SEARCH.md#keeping-the-indexes-current).
- `stage_runner.py` runs long stages behind one progress bar. Each stage is a module command with
  an expected duration. `[PROGRESS] n/m` drives the count. A stage above its high mark is reported
  as slow. Wrap one command as `python -m scripts.tools.stage_runner MODULE [ARGS...] --stage-known KEY`. `--terminal` or `AI_VISIBLE_TERMINAL=1` opens a visible console.

Preview changes with `--dry-run` before applying them. Run from `<repo>`:

```text
python -m scripts.tools.maintenance.rewrite_imports --root scripts --dry-run --move old.module=new.module
python -m scripts.tools.maintenance.rewrite_imports --root scripts --move old.module=new.module
```
