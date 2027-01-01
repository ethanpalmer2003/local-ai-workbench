# Batch entry points

A batch exists for a run a person starts: it prepares the venv, prints a title, pauses at the end and
returns the exit code, through [_run.bat](windows/_run.bat). An agent, a pre-commit hook or another
script calls the module directly instead, because a pause would hang it and the title is noise in a log.

Every batch that only runs a module delegates to [_run.bat](windows/_run.bat), which covers the venv
path, working directory, title, exit code and the terminal wait. The local overlay settings
`batch.pause_always` and `batch.pause_on_error` (both on by default) decide when a wrapper waits for
Enter, so the terminal stays visible after every run by default. The layout check rejects a bare
`pause` in any batch and a shell wrapper without the shared `scripts.shared.batch_pause` helper. The layout check fails a batch that repeats that
work. Placement and naming: [folder rules](../.agents/rules/FOLDERS.md). Entry points are split by target:
`bat/windows/` holds `.bat` files and `bat/linux/` holds the matching `.sh` mirrors.


## _root.bat covers the one

[_root.bat](windows/_root.bat) covers the one other shared step. It resolves the checkout from its
own folder. It stops with the path named when that folder holds no `pyproject.toml`. It leaves the
caller at the root with `REPO_ROOT` set. The batches the runner cannot host call it directly instead of repeating
the check: `call "<repo>/bat/windows/_root.bat" "%~dp0../.." %~nx0`.

Every routine batch has a shell mirror in the matching `bat/linux/` path with the same name and
`.sh` suffix. A `BatchCommand` with `platforms="windows"` or `platforms="linux"` generates only
that platform's wrapper and drops the other one (for example the ComfyUI ROCm pair and the Strata
launcher are Windows-only).

### Linux mirrors

[_run.sh](linux/_run.sh) and [_root.sh](linux/_root.sh) own the same steps on POSIX systems: the venv
python is `.venv/bin/python`, and the pause follows the shared `scripts.shared.batch_pause` settings
like `_run.bat`. The layout check fails a batch whose mirror is missing or names a different
`RUN_MODULE`, except for `WINDOWS_ONLY_BATCHES`.

Routine mirrors are generated from one manifest in
[`scripts/tools/maintenance/batch_commands.py`](../scripts/tools/maintenance/batch_commands.py). Change a
title, module or fixed argument there, then run `python -m scripts.tools.maintenance.batch_commands --write`.
The gate rejects stale or unlisted wrappers. Every entry point here is generated and only points at
a Python module. the module does the work, so Windows and Linux never drift apart. Hand-written
entry points stay in `SPECIAL_BATCHES`: the ComfyUI ROCm launcher pair, which changes with the
framework update. `WINDOWS_ONLY_BATCHES` gathers those and the manifest batches labeled
`platforms="windows"` (the Windows-only manage audits). a batch labeled
`platforms="linux"` keeps only its `.sh`. Launchers keep both wrappers because the Python
module handles the OS.

- [Generated batch index](GENERATED-BATCHES.md) lists every tracked batch with its title and purpose,
  grouped by folder, derived from each batch and its module.
- Review wrappers sit beside their own tree: [formatting](../bat/windows/checks/format_py.bat),
  [repository review](../bat/windows/checks/check_repo.bat), and their Linux mirrors.
