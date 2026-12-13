"""Run the full validation stack in one progress bar, after bringing frameworks up to date.

Frameworks update first so the checks and live stages describe the state the machine is actually in
`--models` adds a read-only source check for the catalog. The model-free gate and suite follow, then
both live suites, which skip themselves when their sources and installations are unchanged. Expected
ranges live in `scripts/config/shared/stage_times.py`.
"""

import argparse
import os
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.shared import stage_times
from scripts.shared import consent, staleness
from scripts.shared.file_sets import maintained_files
from scripts.shared.tables import render_table
from scripts.tests.shared import live_stamp
from scripts.tools import stage_runner

MODULES: dict[str, tuple[str, tuple[str, ...]]] = {
    # ComfyUI is vendor-managed and updated by hand, so it stays out of the automatic preflight
    "frameworks": ("scripts.download.frameworks.update_frameworks", ("--skip-comfyui", "--yes")),
    "models": ("scripts.download.models.updates", ()),
    "gate": ("scripts.review", ("--all", "--push")),
    "suite": ("scripts.tests.run", ("--all", "--push")),
    "launchers": ("scripts.tests.cases.suites.live_frameworks", ("--yes",)),
    "backends": ("scripts.tests.cases.suites.quick_validation", ("--yes",)),
}
ALL_KEYS = ("frameworks", "models", "gate", "suite", "launchers", "backends")
DEFAULT_KEYS = tuple(key for key in ALL_KEYS if key != "models")


def _stage_files() -> dict[str, list[Path]]:
    """The files each hashed stage reads, shared by its fingerprint and its manifest."""
    files = maintained_files()
    python = [path for path in files if path.suffix == ".py"]
    updaters = [
        path
        for path in files
        if path.is_relative_to(project_cfg.SCRIPTS_DIR / "download") or path.is_relative_to(project_cfg.CONFIG_DIR)
    ]
    return {
        "frameworks": updaters,
        "models": [path for path in updaters if path.suffix == ".py"],
        "gate": files,
        "suite": python,
    }


def stage_fingerprints() -> dict[str, str]:
    """What each stage reads, hashed: a stage whose digest still matches is skipped.

    The gate reads every maintained file, the suite reads the Python ones, the preflights read the updater
    and config trees, and both live suites read what `live_stamp` already hashes. Documentation therefore
    invalidates only the gate.
    """
    digests = {key: staleness.fingerprint(paths, project_cfg.BASE_DIR) for key, paths in _stage_files().items()}
    # a requested build is explicit, so it is never skipped for an unchanged fingerprint
    digests["build"] = ""
    live = live_stamp.fingerprint()
    digests["launchers"] = live
    digests["backends"] = live
    return digests


def stage_manifests() -> dict[str, dict[str, str]]:
    """Per-file digests behind each stage fingerprint, so a stale verdict names its files."""
    return {key: staleness.manifest(paths, project_cfg.BASE_DIR) for key, paths in _stage_files().items()}


def _stage(key: str, fingerprints: dict[str, str], manifests: dict[str, dict[str, str]]) -> stage_runner.Stage:
    module, arguments = MODULES[key]
    _, typical, high = stage_times.RANGES[key]
    # update stages keep every line. The checks and live suites keep their tagged summaries
    return stage_runner.Stage(
        key=key,
        module=module,
        arguments=arguments,
        typical=typical,
        high=high,
        stream=key in ("frameworks", "models"),
        fingerprint=fingerprints[key],
        manifest=tuple(sorted(manifests.get(key, {}).items())),
    )


def _build_stage(build: str) -> stage_runner.Stage:
    return stage_runner.Stage(
        key="build",
        module="scripts.download.frameworks.build_frameworks",
        arguments=("--build", "--only", build, "--yes"),
        typical=stage_times.typical("build"),
        high=stage_times.high("build"),
        stream=True,
        fingerprint="",
    )


def plan(
    only: list[str] | None = None, models: bool = False, build: str | None = None
) -> tuple[stage_runner.Stage, ...]:
    """The stages for this run, in execution order. `only` narrows, `models` adds the source check.

    `build` adds a separate build stage after the framework preflight, so the updater never builds.
    """
    keys = list(only) if only else [key for key in ALL_KEYS if models or key in DEFAULT_KEYS]
    fingerprints = stage_fingerprints()
    manifests = stage_manifests()
    stages = []
    for key in keys:
        stages.append(_stage(key, fingerprints, manifests))
        if key == "frameworks" and build:
            stages.append(_build_stage(build))
    return tuple(stages)


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", choices=list(ALL_KEYS), help="run only these stages")
    parser.add_argument("--models", action="store_true", help="also check catalog sources against the Hub")
    parser.add_argument("--force", action="store_true", help="rerun live suites even when they are unchanged")
    parser.add_argument("--no-update", action="store_true", help="skip the framework update preflight")
    parser.add_argument(
        "--build",
        choices=("audiocpp", "avalon", "hrx", "rdna", "whisper"),
        help="add a timed build for this target after updates",
    )
    parser.add_argument("--dry-run", action="store_true", help="print the plan and expected ranges")
    parser.add_argument("--verbose", action="store_true", help="stream every child line instead of the tagged ones")
    consent.flag(parser)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    if args.force:
        os.environ["AI_LIVE_FORCE"] = "1"
    selected = list(args.only) if args.only else None
    if args.no_update:
        # an explicit `--only frameworks` with `--no-update` names nothing to run. Say that instead of
        #   falling back to the default plan, which would quietly run every other stage
        wanted = selected if selected is not None else list(ALL_KEYS)
        selected = [key for key in wanted if key != "frameworks"]
        if not selected:
            print("[FAIL] --no-update leaves no stage to run")
            return 1
    stages = plan(selected, args.models, args.build)
    if args.dry_run:
        print("[INFO] Full validation plan; frameworks update first and live stages skip when unchanged:")
        if stages:
            print(
                render_table(
                    [[stage.key, f"{stage.typical:.0f} s", f"{stage.high:.0f} s", stage.module] for stage in stages],
                    ("stage", "typical", "expected", "module"),
                )
            )
        print(
            f"  {'total':<12} {sum(stage.typical for stage in stages):>4.0f} s when nothing is skipped and nothing updates"
        )
        return 0
    if not consent.ask("Full validation", sum(stage.typical for stage in stages), args.yes):
        return 1
    # the preflight updated the frameworks, so the model and install checks are the point of this run
    os.environ["AI_MODEL_CHECKS"] = "1"
    results = stage_runner.run(
        stages,
        title="validate",
        stream=args.verbose,
        # a stage that installs or updates what a later stage reads records the state it left behind
        fingerprint_after=lambda key: stage_fingerprints()[key],
        manifest_after=lambda key: stage_manifests().get(key, {}),
    )
    return 0 if all(result.status != "failed" for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
