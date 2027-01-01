"""Shared command-line helpers for audit reports and inventory tools."""

import argparse
import sys
from collections.abc import Callable, Iterable


def report_scan(description: str | None, scan: Callable[[], Iterable[str]], argv: list[str] | None = None) -> int:
    """Run one report-only audit command and print each finding line."""
    parser = argparse.ArgumentParser(description=description)
    parser.parse_args(argv)
    for line in scan():
        print(line)
    return 0


def safe_console(streams: tuple[object, ...] | None = None) -> None:
    """Replace characters the console encoding cannot show instead of failing the output loop."""
    for stream in (sys.stdout, sys.stderr) if streams is None else streams:
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")


def flag_parser(description: str | None, flag: str, help_text: str) -> argparse.ArgumentParser:
    """An argument parser with one boolean switch."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(flag, action="store_true", help=help_text)
    return parser


def inventory_parser(description: str | None, no_sizes_help: str) -> argparse.ArgumentParser:
    """An inventory CLI with the shared JSON and size-skipping flags."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--json", action="store_true", help="Print machine-readable rows")
    parser.add_argument("--no-sizes", action="store_true", help=no_sizes_help)
    return parser


def add_subcommands(parser: argparse.ArgumentParser):
    """Attach a required `command` subparser collection and return it."""
    return parser.add_subparsers(dest="command", required=True)
