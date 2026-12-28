"""The overlay's private scan of the tracked tree: it covers the rules, this runs them.

The gate calls the private audit on every change. Nothing here names a category or a term, so the public
tree does not say what it screens. A machine with no overlay reports a skip rather than a pass. Publishing
and the history scan are the overlay's own procedure, under `.agents/rules/PUBLISHING.md`.
"""

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from scripts.config import local_overlay
from scripts.config import project_config as project_cfg
from scripts.shared.io.captured import print_on_failure


def _run_private_audit(
    arguments: list[str],
    *,
    script_provider: Callable[[], Path] | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> int:
    """Run the scan with these arguments. A missing overlay is a skip, never a pass.

    The scan covers its flags and its `--branches --tags` ref scope, so this passes the caller's arguments
    through unchanged and adds none.
    """
    provision = local_overlay.private_audit_script if script_provider is None else script_provider
    execute = subprocess.run if runner is None else runner
    script = provision()
    if not script.is_file():
        print("[SKIP] no local overlay; nothing screened")
        return 0
    inherited = os.environ.get("PYTHONPATH", "")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(project_cfg.BASE_DIR), *filter(None, [inherited])])}
    result = execute(
        [sys.executable, str(script), *arguments],
        cwd=project_cfg.BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    print_on_failure(result)
    return result.returncode


def privacy_check(paths: list[str]) -> int:
    """Screen the given paths through the overlay audit, or every tracked file when the list is empty.

    An empty list means the whole tree to the audit, so a scoped caller passes its live paths
    explicitly and screens nothing at all for a deletions-only range.
    """
    return _run_private_audit(list(paths))
