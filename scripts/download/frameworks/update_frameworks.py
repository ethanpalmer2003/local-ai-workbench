"""Update framework categories. Check every selected tool before applying changes.

a check plus the installs it decides on is minutes of network and unpacking
"""

import argparse
import re
import time
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.shared import deferred as parked_records
from scripts.config.shared import inference_engines
from scripts.download.frameworks import framework_catalog as cfg
from scripts.download.frameworks import toolchains
from scripts.download.frameworks import update_shared as updater
from scripts.download.frameworks.coding_agent.pi import packages as pi_packages
from scripts.shared import consent

UPDATE_SECONDS = 600


def _tokens(text: str) -> set[str]:
    return {token for token in re.split(r"[^a-z0-9]+", text.lower()) if len(token) >= 3}


def _broken_tools(tools: list[cfg.ToolSpec]) -> set[str]:
    """Labels of active tools marked broken in the roster or parked wait-broken, still updated to check for a fix."""
    tokens: set[str] = set()
    for engine in inference_engines.engines():
        if engine.status.value == "broken":
            tokens.update(_tokens(engine.engine))
    for record in parked_records.records():
        if record.wait is not None and record.wait.value == "broken":
            tokens.update(_tokens(record.thing))
    return {updater.tool_label(tool) for tool in tools if tokens & _tokens(tool.name)}


def _mark_broken(summary: updater.UpdateSummary, tools: list[cfg.ToolSpec]) -> None:
    for label in _broken_tools(tools):
        summary.categories[label] = "broken"


def main() -> int:
    """Inactive entries are ignored outright: no check, no network call, no listing.

    asked here, before the first check, so no phase stops the progress for an answer

    line buffered: a window closed mid-update must not leave the plan lost in a buffer
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-comfyui", action="store_true")
    parser.add_argument(
        "--check-only", action="store_true", help="check everything and print groups without installing"
    )
    parser.add_argument("--only", help="select a catalog name or group prefix, for example llamacpp/additions/hrx")
    parser.add_argument("--category", choices=tuple(cfg.CATEGORIES), help="select llama.cpp, TTS/ASR, or other tools")
    consent.flag(parser)
    args = parser.parse_args()
    if not args.check_only and not consent.ask("Framework update", UPDATE_SECONDS, args.yes):
        return 1
    tools = [
        tool
        for tool in cfg.TOOLS
        if (not args.only or tool.name == args.only or tool.name.startswith(args.only + "/"))
        and (not args.category or tool.category == args.category)
    ]
    if not tools:
        parser.error(f"No catalog entries match {args.only!r}")
    tools = [tool for tool in tools if tool.in_use]
    if not tools:
        parser.error(f"No active catalog entries match {args.only!r}")
    summary = updater.UpdateSummary(
        categories={updater.tool_label(tool): tool.category for tool in tools},
        kinds={updater.tool_label(tool): cfg.update_kind(tool) for tool in tools},
    )
    if args.skip_comfyui:
        summary.skipped = [updater.tool_label(tool) for tool in tools if tool.name == "comfyui/rocm"]
        tools = [tool for tool in tools if tool.name != "comfyui/rocm"]
    pi_selected = any(tool.name == "coding_agent/pi" for tool in tools)
    if pi_selected:
        additions, removals = pi_packages.sync_plan()
        summary.package_sync = [f"Install {name}" for name in additions] + [f"Remove {name}" for name in removals]
    cache = project_cfg.component("shared").cache_dir / "framework_updates"
    cache.mkdir(parents=True, exist_ok=True)
    log_path = project_cfg.component("shared").logs_dir / "framework_updates" / f"{time.time_ns()}" / "update.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with (
        updater.staging_scope(cache, prefix="framework-updates-") as folder,
        log_path.open("w", encoding="utf-8", buffering=1) as log,
    ):
        updater.check_tools(tools, Path(folder), summary, log)
        _mark_broken(summary, tools)
        summary.print()
        failed = bool(summary.failures)
        toolchain_rows: list[toolchains.Row] = []
        if not args.only and not args.category:
            toolchain_rows = toolchains.check()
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
                    pi_packages.sync(apply=True)
                failed = updater.apply_updates(tools, Path(folder), summary, log) or failed
                failed = toolchains.apply(toolchain_rows) or failed
                summary.print_timings()
    print(f"\n[INFO] Details: {log_path}")
    print("\n=== COMPLETE ===")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
