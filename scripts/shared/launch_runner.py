"""Run one batch module under the shared single-instance launch registry."""

import os
import subprocess
import sys
from collections.abc import Sequence

from scripts.shared import launch_guard
from scripts.shared.platform import api as platform_api


def _split(argv: Sequence[str]) -> tuple[str, list[str]]:
    args = list(argv)
    if "--" not in args:
        raise SystemExit("[FAIL] launch_runner needs -- <module> [args...]")
    index = args.index("--")
    head, tail = args[:index], args[index + 1 :]
    identity = ""
    if "--identity" in head:
        flag = head.index("--identity")
        identity = head[flag + 1] if flag + 1 < len(head) else ""
    if not identity or not tail:
        raise SystemExit("[FAIL] launch_runner needs --identity <name> -- <module> [args...]")
    if tail[0] == "--exec":
        if len(tail) < 2:
            raise SystemExit("[FAIL] launch_runner --exec needs a command")
        return identity, tail[1:]
    return identity, [sys.executable, "-m", tail[0], *tail[1:]]


def main(argv: Sequence[str] | None = None) -> int:
    identity, command = _split(sys.argv[1:] if argv is None else argv)
    key = f"batch:{identity}"
    launch_guard.replace_existing(key)
    host = platform_api.launcher_host()
    launch_guard.record_launch(
        key, os.getpid(), host_pid=None if host is None else host[0], host_created=None if host is None else host[1]
    )
    try:
        process = subprocess.Popen(command)
        try:
            return process.wait()
        except KeyboardInterrupt:
            process.wait()
            return process.returncode or 130
    finally:
        launch_guard.release_launch(key, os.getpid())


if __name__ == "__main__":
    raise SystemExit(main())
