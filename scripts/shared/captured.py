"""Print a captured subprocess result only when it failed, without expected-warning noise."""

import re
import subprocess

# warnings a healthy run produces on this stack, named once: CRLF-to-LF conversion notices on git add
EXPECTED = (re.compile(r"^warning: in the working copy of '.*', CRLF will be replaced by LF.*$"),)


def visible_lines(text: str) -> list[str]:
    """Output lines minus expected warnings."""
    return [line for line in text.splitlines() if not any(pattern.match(line) for pattern in EXPECTED)]


def print_on_failure(result: subprocess.CompletedProcess[str]) -> None:
    """The captured output of a failed run, stdout then stderr. Success prints nothing."""
    if result.returncode == 0:
        return
    for line in visible_lines(result.stdout):
        print(line)
    for line in visible_lines(result.stderr):
        print(line)
