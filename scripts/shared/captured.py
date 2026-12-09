"""Print a captured subprocess result only when it failed."""

import subprocess


def print_on_failure(result: subprocess.CompletedProcess[str]) -> None:
    """The captured output of a failed run, stdout then stderr. Success prints nothing."""
    if result.returncode == 0:
        return
    print(result.stdout, end="")
    print(result.stderr, end="")
