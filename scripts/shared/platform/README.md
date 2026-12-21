# Shared platform boundary

The repository supports two host targets: Windows 11 and Linux Ubuntu/Mint. `selection.py` is the
one host check, refusing every other operating system. `api.py` is the neutral facade. Callers
import it instead of branching on `sys.platform`, `os.name` or executable suffixes.

- `windows/`: path, desktop, execution-token, process, launch and GPU bindings for Windows 11.
- `linux/`: path, desktop, execution-token, process and launch bindings for Linux Ubuntu/Mint.
- `terminal.py` relaunches a long-running module in a visible console window when asked.
- Domain-specific OS files live under a path segment named `windows/` or `linux/`, with a neutral
  module selecting its target implementation.
- Audit the tree with `python -m scripts.review.tools.platform_audit`. The `platform boundaries`
  gate section fails any OS-specific marker outside this folder or an explicit Windows/Linux area.
