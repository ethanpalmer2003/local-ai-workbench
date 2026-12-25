# Running the review in another repository

Short answer: a new repository with this `project_config.py` shape can run the text checks after
path edits. `REVIEW_GROUPS=generic` selects the common gate and drops the component rules. The
remaining structural checks still assume this repository's folders, roles and owners, so the port is
not yet a two-tweak job.

## Progress

[config.py](core/config.py) now covers the conventional roots, generated pages, baselines, duplicate tool and
profile groups. Path-based text and AST checks read it. `ReviewConfig.for_root` proves the layout
without this repository, and `REVIEW_GROUPS=generic` removes the AI-only gate sections.

[ai_workspace.py](ai_workspace.py) loads the component checks only when one of their sections runs.
A generic gate imports the review core without loading the model, launcher, folder or overlay policy.

## What the config covers

[project_config.py](../config/project_config.py) is the single source for the repository root, source
roots, test roots, state and log roots, review registries and generated pages. [file_sets.py](../shared/file_sets.py)
lists tracked files through git and builds the maintained set from those roots. [text_files.py](registries/text_files.py)
supplies the default tracked-text set. [reuse.py](core/reuse.py) scopes gate sections from the changed paths.

Those layers make the text checks portable in principle. A replacement `project_config.py` with the
same constant names would let the checks find files.

## What still names this repository

| Area | Current dependency |
| --- | --- |
| [layout.py](checks/layout.py) | component keys, model owners, ComfyUI native paths, launcher bindings, test-area taxonomy |
| [docs.py](checks/docs.py) | `notes/`, `.agents/`, running-list names, role rules, generated-page allowlists |
| [kind_audit.py](audit/kind_audit.py), [minimality_audit.py](audit/minimality_audit.py) | configured roots and writer names, with `setting_cases` as the remaining convention |
| [import_floors.py](audit/import_floors.py) | the `scripts/` area names and their allowed direction |
| [model_references.py](checks/model_references.py) | the model catalog and launcher runtimes |
| [private_scan.py](audit/private_scan.py) | the local overlay and its private audit |

The generic gate keeps [unslop.py](checks/prose/unslop.py), [typography.py](checks/prose/typography.py),
[semicolons.py](checks/style/semicolons.py), [annotations.py](checks/style/annotations.py), [bare_any.py](checks/style/bare_any.py),
[type_casts.py](checks/style/type_casts.py), [json_boundaries.py](checks/style/json_boundaries.py),
[comments.py](checks/style/comments.py), [line_length.py](checks/style/line_length.py) and the Python AST checks.
They read the maintained set and their own arguments. They still expect the `scripts/`, `notes/`,
`.agents/` and `bat/` tree names through the maintained set.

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

It needs the same top-level tree, a replaced `project_config.py`, `REVIEW_GROUPS=generic`, the review
tool installs and the git hooks. The generic gate then runs without the component modules. The kind and
minimality reports read their roots and writer names from `ReviewConfig`. Enabling the AI profile still
needs the folders and taxonomy in the table above.
