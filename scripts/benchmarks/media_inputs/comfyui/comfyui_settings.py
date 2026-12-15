"""User-run ComfyUI setting screens. Original VAE and current saved defaults stay intact."""

import argparse
import json
import subprocess
import sys

from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS
from scripts.benchmarks.shared.paths import BenchmarkPaths
from scripts.benchmarks.shared.reporting import report_run
from scripts.config import project_config as project_cfg
from scripts.shared import consent
from scripts.shared.progress import progress
from scripts.shared.timing import timed


def _setting_cases(group: str) -> list[tuple[str, list[str]]]:
    if group == "scaling":
        return [
            (f"{workload}-spatial-{size}-{overlap}", [*options, "--spatial-tile", str(size), str(overlap)])
            for workload, options in (
                ("higher-res", ["--workload", "5", "24", "640"]),
                ("longer-clip", ["--workload", "10", "24", "480"]),
            )
            for size, overlap in ((512, 64), (1024, 256))
        ]
    if group == "focused":
        return [
            ("baseline", []),
            ("dynamic-off", ["--study", "dynamic-off"]),
            ("spatial-1024-256", ["--spatial-tile", "1024", "256"]),
        ]
    if group == "stability":
        return [
            ("monitor-on-a", []),
            ("monitor-off-a", ["--no-vram-monitor"]),
            ("monitor-off-b", ["--no-vram-monitor"]),
            ("monitor-on-b", []),
        ]
    if group == "flags":
        return [
            (case, ["--study", case])
            for case in ("baseline", "smart-on", "autotune-off", "triton-on", "dynamic-off", "pinned-on", "baseline")
        ]
    if group == "spatial":
        return [
            (f"spatial-{size}-{overlap}", ["--spatial-tile", str(size), str(overlap)])
            for size, overlap in ((512, 64), (768, 192), (1024, 256), (512, 64))
        ]
    if group == "temporal":
        return [
            (
                f"temporal-{size}-{overlap}",
                ["--workload", "10", "24", "480", "--temporal-tile", str(size), str(overlap)],
            )
            for size, overlap in ((128, 32), (64, 16), (192, 48), (128, 32))
        ]
    raise ValueError(f"Unknown group: {group}")


def _commands(group: str, repeat: int, reverse: bool, dry_run: bool) -> list[tuple[str, list[str]]]:
    """argparse uses the final occurrence when a case overrides a shared value."""
    common = [
        sys.executable,
        "-m",
        "scripts.benchmarks.media_inputs.comfyui.comfyui_video",
        "--repeat",
        str(repeat),
        "--workload",
        "5",
        "24",
        "480",
        "--vae",
        "diffusion",
        "--spatial-tile",
        "512",
        "64",
        "--temporal-tile",
        "128",
        "32",
    ]
    if group != "flags":
        common += ["--study", "baseline"]
    if dry_run:
        common.append("--dry-run")
    cases = _setting_cases(group)
    if reverse:
        cases.reverse()
    return [(name, common + options) for name, options in cases]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "group",
        choices=("focused", "scaling", "stability", "flags", "spatial", "temporal"),
        nargs="?",
        default="stability",
    )
    parser.add_argument("--repeat", type=int, default=2, help="Clips per fresh server; default 2")
    parser.add_argument("--only", help="Comma-separated case names to run from the group; default runs the whole group")
    parser.add_argument("--reverse", action="store_true", help="Reverse case order for a confirmation pass")
    parser.add_argument("--dry-run", action="store_true", help="Save commands and graphs without launching ComfyUI")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("repeat must be positive")
    plan = _commands(args.group, args.repeat, args.reverse, args.dry_run)
    if args.only:
        wanted = {name.strip() for name in args.only.split(",") if name.strip()}
        unknown = wanted - {name for name, _command in plan}
        if unknown:
            parser.error(f"unknown case(s) in --only for group {args.group}: {', '.join(sorted(unknown))}")
        plan = [(name, command) for name, command in plan if name in wanted]
    paths = BenchmarkPaths(__file__).new_run()
    (paths.artifacts / "plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
    with report_run(paths, "ComfyUI setting screen", "probes", settings=vars(args)) as report:
        print(f"[OUTPUT] {paths.root}", flush=True)
        print(f"[PLAN] {len(plan)} fresh servers; {len(plan) * args.repeat} clips; original VAE only", flush=True)
        for _name, command in progress(plan, "case"):
            subprocess.run(command, cwd=project_cfg.BASE_DIR, check=True)
        if args.dry_run:
            report.status = "dry-run"


if __name__ == "__main__":
    consent.require(BENCHMARK_SECONDS)
    with timed("ComfyUI setting screen"):
        main()
