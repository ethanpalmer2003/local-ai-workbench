"""The overlay's private scan of the tracked tree: it owns the rules, this runs them.

The gate calls `run_private_audit` on every change. `python -m scripts.review --scrub` calls it with
`--scrub` before a publish, and that history scan asks before it reads every commit. Nothing here names
a category or a term, so the public tree does not say what it screens. A machine with no overlay reports
a skip rather than a pass.
"""

import os
import subprocess
import sys

from scripts.config import local_overlay
from scripts.config import project_config as project_cfg
from scripts.shared import consent

# - tree scans run at commit and stay automatic. History and scrub scans read every commit and ask first
CONSENT_ARGUMENTS = ("--history", "--scrub")


def run_private_audit(arguments: list[str]) -> int:
    """Run the scan with these arguments. A missing overlay is a skip, never a pass.

    The scan reads `--branches --tags` itself, so harness scratch refs are already excluded. This passes
    the caller's arguments through and adds none. Its accepted flags are its own (`--history`, `--scrub`,
    `--json`), so an argument invented here would make the scan exit on an unknown option.
    """
    script = local_overlay.private_audit_script()
    if not script.is_file():
        print("[SKIP] no local overlay on this machine, so nothing was screened")
        return 0
    if any(flag in arguments for flag in CONSENT_ARGUMENTS):
        if not consent.confirm(
            "The private audit will read the repository history and this machine's overlay vocabulary",
            given=consent.FLAG in arguments,
        ):
            return 1
        arguments = [argument for argument in arguments if argument != consent.FLAG]
    inherited = os.environ.get("PYTHONPATH", "")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(project_cfg.BASE_DIR), *filter(None, [inherited])])}
    return subprocess.run(
        [sys.executable, str(script), *arguments], cwd=project_cfg.BASE_DIR, env=env, check=False
    ).returncode
