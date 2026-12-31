"""Start the workbench on every interface in the configured launch mode: console or headless."""

import argparse
import os
import subprocess
import sys
from collections.abc import Sequence

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers.workbench.server import main as server_main
from scripts.shared.platform import api as platform_api

LOG_FILE = project_cfg.RUNS_DIR / "temp" / "workbench-autostart.log"
DETACHED_MARKER = "WORKBENCH_DETACHED"
IDENTITY = "AI Workbench"


def server_arguments(argv: Sequence[str]) -> list[str]:
    """The workbench arguments: host on every interface unless the caller chose a host."""
    args = list(argv)
    if "--host" in args:
        return args
    return ["--host", "0.0.0.0", *args]


def detached_command(argv: Sequence[str]) -> list[str]:
    """The command of the background launch registry process for a headless start."""
    return [
        sys.executable,
        "-m",
        "scripts.shared.launch_runner",
        "--identity",
        IDENTITY,
        "--",
        "scripts.launchers.workbench",
        *argv,
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Run the workbench in the console, or detach a headless start through the launch registry."""
    parser = argparse.ArgumentParser(description=__doc__)
    _, extra = parser.parse_known_args(list(sys.argv[1:] if argv is None else argv))
    arguments = server_arguments(extra)
    headless = base_cfg.WORKBENCH.launch_mode.value == "headless"
    if not headless or os.environ.get(DETACHED_MARKER) == "1":
        return server_main(arguments)
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("ab") as log:
        subprocess.Popen(
            detached_command(arguments),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env={**os.environ, DETACHED_MARKER: "1"},
            **platform_api.background_process_options(),
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
