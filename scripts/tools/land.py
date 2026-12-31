"""Stage everything, commit through the scoped hooks, and push."""

import argparse
import subprocess
import sys

from scripts.shared.cli import safe_console
from scripts.shared.io.captured import visible_lines
from scripts.tools.maintenance import sync_repo


def _run(command: list[str]) -> int:
    print("> " + subprocess.list2cmdline(command), flush=True)
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in visible_lines(result.stdout):
        print(line, flush=True)
    for line in visible_lines(result.stderr):
        print(line, file=sys.stderr, flush=True)
    return result.returncode


def main(argv: list[str] | None = None) -> int:
    safe_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-m", "--message", required=True, help="commit message")
    args = parser.parse_args(argv)
    _run([sys.executable, "-m", "scripts.review.tools.ensure_hooks"])
    if _run(["git", "add", "-A"]):
        return 1
    if subprocess.run(["git", "diff", "--cached", "--quiet"]).returncode:
        failed = _run(["git", "commit", "-m", args.message])
        if failed:
            return failed
    else:
        print("[OK] Nothing staged; pushing what is already committed", flush=True)
    if sync_repo.prepare_push():
        return 1
    return _run(["git", "push"])


if __name__ == "__main__":
    raise SystemExit(main())
