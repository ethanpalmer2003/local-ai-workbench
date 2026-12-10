"""Stage everything, commit with the commit-level checks deferred, and push so the full gate runs once."""

import argparse
import os
import subprocess
import sys

from scripts.shared.captured import visible_lines

# the push stage runs the same section set over the same tree, so the commit-level copies are a rerun
DEFERRED = ("gate-scoped", "suite-scoped")


def _run(command: list[str], *, env: dict[str, str] | None = None) -> int:
    print("> " + subprocess.list2cmdline(command), flush=True)
    result = subprocess.run(command, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in visible_lines(result.stdout):
        print(line, flush=True)
    for line in visible_lines(result.stderr):
        print(line, file=sys.stderr, flush=True)
    return result.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-m", "--message", required=True, help="commit message")
    args = parser.parse_args(argv)
    if _run(["git", "add", "-A"]):
        return 1
    env = dict(os.environ)
    env["SKIP"] = ",".join(filter(None, [env.get("SKIP", "").strip(), *DEFERRED]))
    print(f"[SKIP] {', '.join(DEFERRED)}; the push stage runs the full gate and suite", flush=True)
    if subprocess.run(["git", "diff", "--cached", "--quiet"]).returncode:
        failed = _run(["git", "commit", "-m", args.message], env=env)
        if failed:
            return failed
    else:
        print("[OK] Nothing staged; pushing what is already committed", flush=True)
    return _run(["git", "push"])


if __name__ == "__main__":
    raise SystemExit(main())
