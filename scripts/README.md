# Helper wrappers

Helper wrappers cover benchmarks, checks, state management, model commands, framework builds,
updates and landing. Their `.bat` files sit under `scripts/windows/` and the matching `.sh` mirrors
under `scripts/linux/`.

Wrappers delegate to [_run.bat](windows/_run.bat) or [_run.sh](linux/_run.sh), which handle the
working directory, title, exit code and pause. Those runners call [_root.bat](windows/_root.bat) or
[_root.sh](linux/_root.sh) to resolve the checkout. `uv run --frozen --group dev` creates or syncs
`.venv` from `uv.lock` when needed. The layout check rejects a bare `pause` and requires each shell
mirror to name the same `RUN_MODULE`.

The manifest in [`src/tools/maintenance/batch_commands.py`](../src/tools/maintenance/batch_commands.py)
is the single owner for generated wrappers. Change a title, module or fixed argument there, then run
`python -m src.tools.maintenance.batch_commands --write`. Hand-written entry points stay in
`SPECIAL_BATCHES`, including the ComfyUI launcher pair. Placement and naming:
[folder rules](../.agents/rules/FOLDERS.md).
