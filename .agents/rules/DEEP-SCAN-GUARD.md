# Deep scan guard

A scan that would walk a measured heavy local tree is refused. Those trees hold most repository
files, and the scan runs for minutes. The policy is
[harness/policies/deep_scan.js](../../harness/policies/deep_scan.js). [opencode/guards](../../harness/opencode/guards/index.js)
is the OpenCode adapter, and the other active harnesses load the same policy through shared guards.
An edit reaches the next harness start, not the running one.

## What is excluded

- The scan blocklist is the explicit `scan` list in
  [heavy_trees.json](../../harness/policies/heavy_trees.json), plus cache names heavy wherever they
  appear (`.git`, `.venv*`, `node_modules`, `__pycache__`, `.ruff_cache`).
- The broad roots in `.gitignore` still protect writes to installed code and data, but they do not
  decide scans.
- [Local tree counts](../../notes/LOCAL-TREE-COUNTS.md) records the measured counts, the blocked
  subtrees and the small ignored folders that remain searchable.
- Privacy belongs to publishing, not to local search.

## What is denied

- A recursive shell call that names a blocked tree or a folder above one. The ancestor rule stops a parent
  scan from bypassing a blocked subtree.
- A recursive flag with no root at all, which starts at the workspace root.
- A `glob` or `grep` whose `path` is inside a blocked tree or is a folder above one, because both tools match
  at any depth.

Everything else passes. That covers a recursive scan of a small sibling or source folder, a listing
of a specific folder, a command with no recursive flag, and a flag written inside quotes.
A specific file inside a blocked tree stays
readable with the read tool or `Select-String -Path`.

## What the denial says

- The reason names the offending path or token and the blocklist entry that matched. That entry is the
  heavy scan tree the path is inside or above, or the repeating folder segment such as `.venv` and its
  heavy name. When the named folder contains heavy trees, it includes a listing that prunes them:
  `rg --files <folder> -g '!**/<tree>/**'`.
- The reason names the replacement: `git grep` or `git ls-files` for tracked text, a direct read for one file
  inside a heavy tree, and the guides.
- `python -m scripts.review.audit.locate_files SUFFIX` walks only the configured roots. It stops at
  a fixed depth (`--depth`, default 4) or at a whole-target file budget (`--max-files N`, with no
  depth limit).
- Exceeding the budget counts the target and fails before printing matches, reporting the file
  count and limit.
- [Code search](CODE-SEARCH.md) lists the tool per question, and [the rules index](../README.md)
  lists every agent document.

## Limits

A guard can deny but cannot rewrite a command, so it must name the allowed form. It matches names in the
tool arguments, so an assembled path that never spells a tree name slips past. The OS-level ACL is the
only rule no tool call can bypass. Options live in [HARNESS.md](HARNESS.md).
