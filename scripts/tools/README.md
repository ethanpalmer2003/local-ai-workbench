# Repository tools

Entry points run from the repository root as `python -m scripts.tools.<group>.<module>`.

- `maintenance/`: cleanup, framework_admin, model_admin, strata_pack_admin, rename_path, rewrite_imports, rewrite_model_paths, python_upgrade, state_cleanup and sync_repo.
- `diagnostics/`: low_integrity, local_work, strata_profile, locate_files, rocm_inventory and trash_inventory.
- `reporting/`: capability_matrix, default_stack, language_matrix, asr_engines, engine_roster, evidence_ladder, yaml_table, model_memory, model_support and sample_code.
- `input/`: get_tts_voices, split_from_csv and tune_silence.
- Runners: probe_runner, land, push_schedule, refresh_index and stage_runner.

## Ownership

- `model_admin` edits the model catalog, generated ids and model references. It moves retired weights to trash.
- `rename_path` moves a tracked file or folder and repoints paths, dotted module names and imports. Preview with `--move OLD=NEW`, then apply with `--apply`.
- `state_cleanup` prunes regenerable state by age class. `cleanup.py` retires superseded evidence.
- `refresh_index` rebuilds the code indexes. `stage_runner` wraps long commands with progress and timing. `sync_repo` keeps edits and pushes linear: `start` fetches and fast-forwards a clean checkout, `prepush` refuses a behind branch, and `land` rebases local commits.
- `yaml_table` prints YAML records as tables. Each tool's `--help` and docstring own its arguments.
