"""Run the full update path in order: quick updates, models, then the long stages.

Quick framework and toolchain work stays in update_frameworks. model weights stay in update_models.
This module only orders the steps so one command covers every routine update. Each step runs as its
own process, so one failure is reported without hiding the remaining steps.
"""

import argparse
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from src.shared import consent
from src.shared.progress import progress
from src.shared.tables import render_table

FULL_UPDATE_SECONDS = 3600


@dataclass(frozen=True)
class Step:
    """One child update process and whether it is part of the long pass."""

    key: str
    label: str
    module: str
    arguments: tuple[str, ...] = ()
    long: bool = False


STEPS = (
    Step("frameworks", "Framework updates", "src.download.frameworks.update_frameworks", (consent.FLAG,)),
    Step("models", "Model updates", "src.download.models.update_models", (consent.FLAG,)),
    Step("environment", "Python environment", "src.tools.maintenance.sync_python_env", (), True),
    Step("corpora", "Benchmark corpora", "src.download.benchmarks", ("--download", consent.FLAG), True),
    Step("builds", "Source builds", "src.download.frameworks.build_frameworks", ("--build", consent.FLAG), True),
)
LONG_KEYS = tuple(step.key for step in STEPS if step.long)


def command(step: Step, executable: str | None = None, *, update_prerequisites: bool = False) -> list[str]:
    """The child command that runs one step in a clean interpreter."""
    arguments = list(step.arguments)
    if update_prerequisites and step.key == "frameworks":
        arguments.append("--update-prerequisites")
    return [sys.executable if executable is None else executable, "-m", step.module, *arguments]


def _selected(args: argparse.Namespace, parser: argparse.ArgumentParser) -> list[Step]:
    if args.long_only and args.only:
        parser.error("--long-only and --only are exclusive")
    if args.only:
        return [step for step in STEPS if step.key in args.only]
    if args.long_only:
        return [step for step in STEPS if step.long]
    return list(STEPS)


def main(argv: Sequence[str] | None = None, *, runner: Callable[..., Any] = subprocess.run) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", choices=tuple(step.key for step in STEPS), help="run only these steps")
    parser.add_argument(
        "--long-only", action="store_true", help="run only the long steps: environment, corpora and builds"
    )
    parser.add_argument("--dry-run", action="store_true", help="print the ordered commands and stop")
    parser.add_argument(
        "--update-prerequisites",
        action="store_true",
        help="also install or update host build prerequisites during the framework step",
    )
    consent.flag(parser)
    args = parser.parse_args(None if argv is None else list(argv))
    steps = _selected(args, parser)
    if args.dry_run:
        lines = [
            (
                step.key,
                step.label,
                subprocess.list2cmdline(command(step, update_prerequisites=args.update_prerequisites)),
            )
            for step in steps
        ]
        print(render_table(lines, ("step", "what", "command")))
        return 0
    if not consent.ask("Full update", FULL_UPDATE_SECONDS, args.yes):
        return 1
    rows: list[tuple[str, str, str]] = []
    failed = False
    for step in progress(steps, "full update"):
        started = time.perf_counter()
        result = runner(command(step, update_prerequisites=args.update_prerequisites), check=False)
        code = int(result.returncode or 0)
        rows.append((step.key, "ok" if code == 0 else "failed", f"{time.perf_counter() - started:.1f} s"))
        if code:
            print(f"[FAIL] {step.key} exited {code}", flush=True)
            failed = True
    print()
    print(render_table(rows, ("step", "result", "time")))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
