# Batch entry points

A batch exists for a run a person starts: it prepares the venv, prints a title, pauses at the end and
returns the exit code, through [_run.bat](_run.bat). An agent, a pre-commit hook or another script calls
the module directly instead, because a pause would hang it and the title is noise in a log.

Every batch that only runs a module delegates to [_run.bat](_run.bat), which owns the venv path, working
directory, title, pause and exit code; the layout check fails a batch that repeats that work. Placement
and naming: [folder rules](../.agents/FOLDERS.md).

- [Generated batch index](GENERATED-BATCHES.md) lists every tracked batch with its title and purpose,
  grouped by folder, derived from each batch and its module.
- Review wrappers sit beside their own tree: [formatting](../scripts/review/format_py.bat) and
  [repository review](../scripts/review/check_repo.bat).
