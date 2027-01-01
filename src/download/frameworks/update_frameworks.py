"""Update framework purpose groups. Check every selected tool before applying changes.

a check plus the installs it decides on is
minutes of network and unpacking
"""

import argparse
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from src.config import project_config as project_cfg
from src.config.shared import deferred as parked_records
from src.config.shared import inference_engines
from src.download.frameworks import framework_catalog as cfg
from src.download.frameworks import prerequisites, toolchains
from src.download.frameworks import update_shared as updater
from src.download.frameworks.coding_agent.pi import packages as pi_packages
from src.shared import consent

UPDATE_SECONDS = 600


@dataclass(frozen=True)
class UpdateRuntime:
    """Collaborators and roots a test can supply to one update run."""

    tools: list[cfg.ToolSpec] | None = None
    process_tool: Callable[..., Any] | None = None
    toolchain_check: Callable[..., list[toolchains.Row]] | None = None
    toolchain_apply: Callable[..., bool] | None = None
    prerequisite_check: Callable[..., list[prerequisites.Row]] | None = None
    prerequisite_apply: Callable[..., bool] | None = None
    pi_sync_plan: Callable[..., tuple[list[str], list[str]]] | None = None
    pi_sync: Callable[..., Any] | None = None
    cache_dir: Path | None = None
    logs_dir: Path | None = None


def _tokens(text: str) -> set[str]:
    return {token for token in re.split(r"[^a-z0-9]+", text.lower()) if len(token) >= 3}


def _broken_tools(tools: list[cfg.ToolSpec]) -> set[str]:
    """Labels of active tools marked broken in the roster or parked for an upstream fault.

    They are still updated, to check for a fix.
    """
    tokens: set[str] = set()
    for engine in inference_engines.engines():
        if engine.status.value == "broken":
            tokens.update(_tokens(engine.engine))
    for record in parked_records.records():
        if record.cause.detail.startswith("Upstream fault"):
            tokens.update(_tokens(record.thing))
    return {updater.tool_label(tool) for tool in tools if tokens & _tokens(tool.name)}


def _mark_broken(summary: updater.UpdateSummary, tools: list[cfg.ToolSpec]) -> None:
    for label in _broken_tools(tools):
        summary.overrides[label] = "broken"


def _finish_prerequisites(
    update: bool, rows: list[prerequisites.Row], apply_prerequisites: Callable[..., bool]
) -> bool:
    if update:
        return apply_prerequisites(rows)
    if any(row.status in {"available", "missing"} for row in rows):
        print("[INFO] Host prerequisites are behind or missing. Rerun with --update-prerequisites to install them.")
    return False


def _select_tools(
    args: argparse.Namespace, catalog: list[cfg.ToolSpec], parser: argparse.ArgumentParser
) -> list[cfg.ToolSpec]:
    if args.reinstall and not args.only:
        parser.error("--reinstall requires --only NAME")
    tools = [
        tool
        for tool in catalog
        if (not args.only or tool.name == args.only or tool.name.startswith(args.only + "/"))
        and (not args.category or any(group in cfg.tool_groups(tool.name) for group in cfg.group_leaves(args.category)))
    ]
    if not tools:
        parser.error(f"No catalog entries match {args.only!r}")
    if args.reinstall:
        tools = [replace(tool, in_use=True) for tool in tools]
    else:
        tools = [tool for tool in tools if tool.in_use]
    if not tools:
        parser.error(f"No active catalog entries match {args.only!r}")
    return tools


def main(argv: list[str] | None = None, *, runtime: UpdateRuntime | None = None) -> int:
    """Inactive entries are skipped unless --only and --reinstall explicitly select one.

    asked here, before the first check, so no phase stops the progress for an answer
    line buffered: a window closed mid-update must not leave the plan lost in a buffer
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-comfyui", action="store_true")
    parser.add_argument(
        "--check-only", action="store_true", help="check everything and print groups without installing"
    )
    parser.add_argument(
        "--update-prerequisites",
        action="store_true",
        help="also install or update host build prerequisites reported by the prerequisite check",
    )
    parser.add_argument("--only", help="select a catalog name or group prefix, for example hrx")
    parser.add_argument(
        "--reinstall",
        action="store_true",
        help="include inactive catalog rows selected by --only, for explicit reinstalls",
    )
    parser.add_argument(
        "--category",
        choices=tuple(cfg.CATEGORIES),
        help="select a purpose parent, leaf or tool group, for example llm, asr or harnesses",
    )
    consent.flag(parser)
    args = parser.parse_args(argv)
    if args.update_prerequisites and (args.only or args.category):
        parser.error("--update-prerequisites runs on the full pass, without --only or --category")
    if not args.check_only and not consent.ask("Framework update", UPDATE_SECONDS, args.yes):
        return 1
    catalog = cfg.TOOLS if runtime is None or runtime.tools is None else runtime.tools
    tools = _select_tools(args, catalog, parser)
    summary = updater.UpdateSummary(
        group_members={updater.tool_label(tool): cfg.tool_groups(tool.name) for tool in tools},
        kinds={updater.tool_label(tool): cfg.update_kind(tool) for tool in tools},
    )
    if args.skip_comfyui:
        summary.skipped = [updater.tool_label(tool) for tool in tools if tool.name == "comfyui/rocm"]
        tools = [tool for tool in tools if tool.name != "comfyui/rocm"]
    pi_selected = any(tool.name == "coding_agent/pi" for tool in tools)
    plan_pi = pi_packages.sync_plan if runtime is None or runtime.pi_sync_plan is None else runtime.pi_sync_plan
    sync_pi = pi_packages.sync if runtime is None or runtime.pi_sync is None else runtime.pi_sync
    if pi_selected:
        additions, removals = plan_pi()
        summary.package_sync = [f"Install {name}" for name in additions] + [f"Remove {name}" for name in removals]
    cache_root = (
        project_cfg.component("shared").cache_dir if runtime is None or runtime.cache_dir is None else runtime.cache_dir
    )
    logs_root = (
        project_cfg.component("shared").logs_dir if runtime is None or runtime.logs_dir is None else runtime.logs_dir
    )
    cache = cache_root / "framework_updates"
    cache.mkdir(parents=True, exist_ok=True)
    log_path = logs_root / "framework_updates" / f"{time.time_ns()}" / "update.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    process_tool = updater.process_tool if runtime is None or runtime.process_tool is None else runtime.process_tool
    check_toolchains = (
        toolchains.check if runtime is None or runtime.toolchain_check is None else runtime.toolchain_check
    )
    apply_toolchains = (
        toolchains.apply if runtime is None or runtime.toolchain_apply is None else runtime.toolchain_apply
    )
    check_prerequisites = (
        prerequisites.check if runtime is None or runtime.prerequisite_check is None else runtime.prerequisite_check
    )
    apply_prerequisites = (
        prerequisites.apply if runtime is None or runtime.prerequisite_apply is None else runtime.prerequisite_apply
    )
    with (
        updater.staging_scope(cache, prefix="framework-updates-") as folder,
        log_path.open("w", encoding="utf-8", buffering=1) as log,
    ):
        updater.check_tools(tools, Path(folder), summary, log, process=process_tool)
        _mark_broken(summary, tools)
        summary.print()
        failed = bool(summary.failures)
        toolchain_rows: list[toolchains.Row] = []
        prerequisite_rows: list[prerequisites.Row] = []
        if not args.only and not args.category:
            toolchain_rows = check_toolchains()
            prerequisite_rows = check_prerequisites()
        if not args.check_only:
            pi_needs_sync = pi_selected and bool(summary.package_sync)
            if updater.stop_update_services(
                tools, summary, log, extra_names=("coding_agent/pi",) if pi_needs_sync else ()
            ):
                print("\n=== UPDATE BLOCKED ===")
                print("[INFO] - At least one related service could not be stopped; no updates were started.")
                failed = True
            else:
                failed = updater.save_pending_patches(summary, log) or failed
                if pi_needs_sync:
                    print("\n=== PI PACKAGE SYNC ===")
                    sync_pi(apply=True)
                failed = updater.apply_updates(tools, Path(folder), summary, log, process=process_tool) or failed
                failed = apply_toolchains(toolchain_rows) or failed
                failed = (
                    _finish_prerequisites(args.update_prerequisites, prerequisite_rows, apply_prerequisites) or failed
                )
                summary.print_timings()
    print(f"\n[INFO] Details: {log_path}")
    print("\n=== COMPLETE ===")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
