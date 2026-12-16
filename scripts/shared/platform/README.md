# Shared platform boundary

The repository supports two host targets: Windows 11 and Linux Ubuntu/Mint. `selection.py` is the
one host check, refusing every other operating system. `api.py` is the neutral facade. Callers
import it instead of branching on `sys.platform`, `os.name` or executable suffixes.

- `windows/`: path, desktop, execution-token and process bindings for Windows 11.
- `linux/`: path, desktop and execution-token bindings for Linux Ubuntu/Mint.
- Audit legacy OS-specific text outside this folder with `python -m scripts.review.tools.platform_audit`.
  Remaining occurrences must be categorized in [platform-boundaries.json](../../review/registries/platform-boundaries.json).
  The `platform boundaries` gate section fails a new uncategorized file or a marker count above its
  reviewed entry.
