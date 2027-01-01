# Guard tests

The checks that enforce a rule from [failure modes](../../../../../../.agents/skills/custom/failure-modes/SKILL.md) rather than judge a
document or a source shape. Each file covers one guard and names the mistake it refuses, so a row in the
`Guarded` section can point at the behavior a reader can rerun.

| File | Guard |
| --- | --- |
| `test_docs_tables.py` | a table row must have as many cells as its header |
| `test_failure_register.py` | a guarded row must link the file holding its guard |
| `test_layout_page_paths.py` | a write target is a `project_config` constant, never built from `__file__` |
| `test_scratch_path.py` | a scratch path names the misplaced-assertion mistake when read after its block |
