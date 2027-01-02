# Main launchers

Main launchers start a stack or the workbench. `bin/windows/` holds Windows entry points and
`bin/linux/` the matching Linux shell mirrors. Browser launchers sit under `browser/`, including ComfyUI
and the hidden workbench shortcut.

Each launcher sets its title and Python module, then calls the shared runner under
[scripts/](../scripts/README.md) for the venv, working directory, exit code and terminal pause.
Agents and hooks call the Python module directly instead.

Helper wrappers and maintenance commands live under [scripts/](../scripts/README.md). Folder and
naming rules: [folder rules](../.agents/rules/FOLDERS.md).

- [Generated batch index](../docs/GENERATED-BATCHES.md) lists every tracked batch with its title and
  purpose, grouped by folder.
