# Running the review in another repository

Short answer: a new repository with this `project_config.py` shape would run the text checks after
path edits. The structural checks would still reject its folders, roles and model owners until they
received a matching review profile. This is not yet a two-tweak port.

## What the config owns

[project_config.py](../config/project_config.py) is the single source for the repository root, source
roots, test roots, state and log roots, review registries and generated pages. [file_sets.py](../shared/file_sets.py)
lists tracked files through git and builds the maintained set from those roots. [text_files.py](registries/text_files.py)
supplies the default tracked-text set. [reuse.py](reuse.py) scopes gate sections from the changed paths.

Those layers make the text checks portable in principle. A replacement `project_config.py` with the
same constant names would let the checks find files.

## What still names this repository

| Area | Current dependency |
| --- | --- |
| [layout.py](checks/layout.py) | component keys, model owners, ComfyUI native paths, launcher bindings, test-area taxonomy |
| [docs.py](checks/docs.py) | `notes/`, `.agents/`, running-list names, role rules, generated-page allowlists |
| [kind_audit.py](audit/kind_audit.py), [minimality_audit.py](audit/minimality_audit.py) | `benchmarks/`, `tests/cases/probes`, `CasePaths`, `BenchmarkPaths`, `setting_cases` |
| [import_floors.py](audit/import_floors.py) | the `scripts/` area names and their allowed direction |
| [model_references.py](checks/model_references.py) | the model catalog and launcher runtimes |
| [private_scan.py](audit/private_scan.py) | the local overlay and its private audit |
| [text_files.py](registries/text_files.py) | the pinned language corpus path used for masking |

The text checks are closer to generic. [unslop.py](checks/unslop.py), [typography.py](checks/typography.py),
[semicolons.py](checks/semicolons.py), [annotations.py](checks/annotations.py), [bare_any.py](checks/bare_any.py),
[comments.py](checks/comments.py), [line_length.py](checks/line_length.py) and the Python AST checks read
the maintained set and their own arguments. They still expect the `scripts/`, `notes/`, `.agents/` and
`bat/` tree names through the maintained set.

## Genericization order

1. Add one review config for tracked roots, text suffixes, source and test trees, baseline folder,
   generated pages and document roles. Read it from `project_config` once.
2. Move every generic check to that config. A checker then names no repository folder.
3. Keep this repository's layout, docs, model and kind rules in an optional profile. A new repo can
   enable the profile when it copies the same tree shape.
4. Make each audit declare the config keys it needs. A missing key should disable that audit with one
   line, not fail the whole gate.
5. Prove the generic set on a small test repository before calling the review portable.

## What a new repository needs today

It needs the same top-level tree, a replaced `project_config.py`, the review tool installs and the
git hooks. The text checks can then run. The structural checks need edits in the files listed above.
The profile split above is the work that turns that list into a small configuration task.
