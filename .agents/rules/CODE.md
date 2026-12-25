# Code

- Direct flow. A helper carries reused behavior, a class carries state or policy.
- One way per job: keep one implementation and entry point. Replace the owner and migrate callers in the same change, with no parallel helper, writer or schema. [one-way audit](../../scripts/review/tools/one_way.py) gates both.
- A file opens with constants and helpers in order of use and ends with its entry function and `__main__` guard.
- One wait, one probe, one timer: [wait.py](../../scripts/shared/wait.py) covers `wait_ready` and `http_ready`, [timing.py](../../scripts/shared/timing.py) covers `timed`. A different question gets its own name.
- A name is explained once, in its owner's docstring. An import says why this module needs it, never what it does.

## A name we expect

- A name we expect to search for later stays specific. A folder, constant or keyword that a future
  sweep must find should not be a word the codebase also uses in prose (`media` -> `media_inputs`).
  `layout.VAGUE_AREAS` refuses the generic versions of these names.
- Functions stay at McCabe complexity 10 or below. Extract by responsibility, and keep unexpected tracebacks.
- Abnormal state is raised and caught, not flattened into a value: a missing upstream is `NoUpstreamError`, so an empty list means a clean tree. A sentinel stays only where the caller reads it as no evidence.
- A Python file stays under `MAX_FILE_LINES` (800, `inventory_code`), warns from `WARN_FILE_LINES` (600), and fails above the cap. Signatures stay under the annotation cap.
- Keep lifecycle (`Startup`, `Request`, `StartupRequest`) and scope (`Generic`, `Shared`) explicit in settings.

## Preserve external keys, flags

- Preserve external keys, flags and IDs. Fix a contract where it is defined.
- Suppressions live in `pyproject.toml`. Inline `# noqa` is rejected. restructure and narrow the glob.
- HTTP: `requests` is the client, probes included `httpx` for HTTP/2 or async. `urllib.request` is legacy and shrinks as files are touched. `dynamic_imports.py` refuses unlisted loaders. Uv and `uv.lock` are the only package manager and resolution.
- Shared path/model/proxy defaults live in configuration. Orchestration switches stay local.
- General and specific code stay apart, in modules and inside functions alike. A shared mechanism
  (lifecycle, transport, generation plumbing, a benchmark runner) lives at the general owner and
  names no domain.

## Domain specifics (model files

- Domain specifics (model files, vocabularies, sampler or profile names) live in the domain module
  that calls it. They stay isolated in named builders or constants at the edge, never interleaved
  through the general logic.
- The same split applies to helpers, restrictions, and benchmark tools. Promote a specific helper to
  the general owner on its second domain, and keep a general helper free of domain nouns.
- Signatures and calls stay single-line up to 120 characters, pass-through arguments last.
- No line exceeds 120 characters: `checks/line_length.py` accepts template and token-like strings and flags prose and code. `python -m scripts.review.registries.limits` prints every rule and exception.
- Trash is grouped by day (`trash/YYYY-MM-DD`, `config/trash.py`). Empty directories are deleted.

## ASCII punctuation only

- ASCII punctuation only: `scripts/review/checks/prose/typography.py` rejects dashes, curly quotes, ellipsis, no-break spaces and a spaced dash in prose.
- YAML scalars are plain unless syntax requires quotes (leading indicator, empty key, or type preservation), and then use double quotes. Single quotes stay out of authored YAML. The yaml style gate section enforces the quote rule and the `.yaml` extension outside tool-owned names.
- Pick defaults from measured evidence, caveats attached.
- Use what the framework or model already reports instead of a copy. A tracked page keeps only what renders with no weight installed.

## Imports and paths

- Import heavy or optional dependencies where they are used. Keep python-dotenv optional.
- Dependencies stay as new as every dependent allows: read `dist-info`, re-lock with uv, delete pins nothing imports. Exact pins need a reason in [PINS](../../notes/PINS.md).
- Import `project_cfg` from `config/project_config.py` and launcher settings module-qualified from their owner: `base_cfg` from `config/launcher_base.py`, `profile_cfg` from `config/launcher_profiles.py`, `speech_cfg` from `config/launcher_speech.py`.
- Derive paths from canonical roots, create directories explicitly, and write generated image bytes to the target file.

## Execution

- Run modules as `scripts.*` from `<repo>`. Wrappers set the working directory.
- Report drops, fallbacks and ignored inputs where they happen. Stay silent otherwise.

## Checks

- Run allowed import/path checks and focused regressions. Hooks run types. Do not broaden a passing check without reason or skip test deferrals.
