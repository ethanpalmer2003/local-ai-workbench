"""Check and recompile every framework that has to be built by hand.

A source build is minutes of compiler work, so it asks before starting. A foreground build that
outlives the bound is a hang, not a slow compiler. The module records what each target last built,
so a source update is told apart from a current binary.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from src.config import project_config as project_cfg
from src.config.coding_agent import clients as agent_settings
from src.download.frameworks.speech.asr import whispercpp
from src.shared import consent
from src.shared.platform import api as platform_api
from src.shared.tables import render_table

BUILD_SECONDS = 900
BUILD_LIMIT_SECONDS = 3600
BUILD_STATE = project_cfg.component("shared").cache_dir / "framework_builds.json"

HRX_ROOT = project_cfg.component("hrx").framework_dir
RDNA_SOURCE = project_cfg.LLAMACPP_FRAMEWORK_DIR / "rdna"


def _whisper_commit() -> str | None:
    """The commit of the checkout a Whisper build would compile."""
    source = whispercpp.newest_checkout(whispercpp.build_tool())
    return whispercpp.checkout_head(source) if source else None


@dataclass(frozen=True)
class BuildTarget:
    """One named build target, with its checkout rule and server arguments.

    A deferred build runs only when it is named, so a plain build never starts a test arm. A target
    whose checkout is chosen at build time names its own commit instead of a fixed path. The build
    command clones its own checkout, so a missing source is a starting point, not a fault.
    """

    key: str
    label: str
    sources: tuple[Path, ...]
    binary: Path
    command: tuple[str, ...]
    cwd: Path
    note: str = ""
    deferred: bool = False
    commit: Callable[[], str | None] | None = None
    clones_source: bool = False
    latest_flag: bool = False

    @property
    def name(self) -> str:
        return self.key

    @property
    def build_command(self) -> tuple[str, ...]:
        return self.command


TARGETS = (
    BuildTarget(
        "avalon",
        "Avalon",
        (project_cfg.AVALON_FRAMEWORK_DIR,),
        project_cfg.AVALON_SERVER_EXE,
        ("cmake", "--build", "build", "--target", "llama-server"),
        project_cfg.AVALON_FRAMEWORK_DIR,
    ),
    BuildTarget(
        "hrx",
        "HRX",
        (HRX_ROOT / "llama.cpp", HRX_ROOT / "hrx-system", HRX_ROOT / "rocm-systems"),
        HRX_ROOT / "runtime" / project_cfg.exe_name("llama-server"),
        (sys.executable, "-m", "src.download.frameworks.llamacpp.hrx.windows.build", "--install"),
        project_cfg.BASE_DIR,
        "applies applicable registry fixes and builds the current checkouts",
        deferred=True,
    ),
    BuildTarget(
        "rdna",
        "RDNA-boosts",
        (RDNA_SOURCE,),
        RDNA_SOURCE / "build" / "bin" / project_cfg.exe_name("llama-server"),
        (sys.executable, "-m", "src.download.frameworks.llamacpp.windows.rdna_build", "--build-llamacpp-rdna"),
        project_cfg.BASE_DIR,
        clones_source=True,
        latest_flag=True,
    ),
    BuildTarget(
        "whisper",
        "Whisper Vulkan",
        (),
        project_cfg.framework_install_dir("speech/asr/whispercpp/vulkan-build") / project_cfg.exe_name("whisper-cli"),
        (sys.executable, "-m", "src.download.frameworks.speech.asr.whispercpp", "--build"),
        project_cfg.BASE_DIR,
        "compiles the newest source-b* checkout with the Vulkan SDK and Visual Studio tools",
        commit=_whisper_commit,
        latest_flag=True,
    ),
    BuildTarget(
        "freehand",
        "FreeHand",
        (agent_settings.FREEHAND_CLIENT.framework_dir,),
        agent_settings.FREEHAND_CLIENT.exe,
        (sys.executable, "-m", "src.download.frameworks.coding_agent.freehand.build", "--build"),
        project_cfg.BASE_DIR,
        "builds the Electron desktop app and bundled CLI from the source checkout",
        deferred=True,
    ),
)


def _targets(only: list[str] | None = None) -> list[BuildTarget]:
    return [target for target in TARGETS if not only or target.key in only]


def _buildable(selected: list[BuildTarget]) -> list[BuildTarget]:
    """The targets a plain build runs. A deferred one waits until it is named."""
    return [target for target in selected if not target.deferred]


def _state(state_path: Path | None = None) -> dict[str, dict[str, object]]:
    path = BUILD_STATE if state_path is None else state_path
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {key: value for key, value in payload.items() if isinstance(value, dict)}


def _save_state(state: dict[str, dict[str, object]], state_path: Path | None = None) -> None:
    path = BUILD_STATE if state_path is None else state_path
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def _source_commit(target: BuildTarget) -> str | None:
    if target.commit is not None:
        return target.commit()
    commits = []
    for source in target.sources:
        if not source.is_dir():
            return None
        result = subprocess.run(
            ["git", "-C", str(source), "rev-parse", "HEAD"], capture_output=True, text=True, check=False
        )
        if result.returncode != 0:
            return None
        commits.append(result.stdout.strip())
    return "+".join(commits)


def _status(target: BuildTarget, state_path: Path | None = None) -> tuple[str, str | None, str | None]:
    """build state, source commit and last built time. One word a reader can act on."""
    commit = _source_commit(target)
    if commit is None:
        return "source missing", None, None
    record = _state(state_path).get(target.key)
    built = str(record.get("built_at")) if record and record.get("built_at") else None
    if not target.binary.is_file():
        return "missing", commit, built
    if record is None:
        return "no record", commit, built
    if record.get("source_commit") != commit:
        return "stale", commit, built
    return "current", commit, built


def _check(targets: list[BuildTarget]) -> None:
    rows = []
    for target in targets:
        state, commit, built = _status(target)
        rows.append(
            (target.name, state, (commit or "-")[:12], "yes" if target.binary.is_file() else "no", built or "-")
        )
    print(render_table(rows, ("target", "status", "source", "binary", "last build")))
    deferred = [target for target in targets if target.deferred]
    if deferred:
        print(
            render_table(
                [[target.name, f"deferred ({target.note}); build it with --only {target.name}"] for target in deferred],
                ("target", "finding"),
            )
        )


def _record(
    target: BuildTarget,
    commit: str,
    seconds: float,
    state_path: Path | None = None,
    command: tuple[str, ...] | None = None,
) -> None:
    state = _state(state_path)
    state[target.key] = {
        "source_commit": commit,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "seconds": round(seconds, 1),
        "command": list(command or target.command),
    }
    _save_state(state, state_path)


def _launch_detached(target: BuildTarget, command: str, argv: list[str]) -> None:
    platform_api.launch_detached_build(target.name, command, argv, target.cwd, project_cfg.BASE_DIR)


def _build_env() -> dict[str, str]:
    """Prepend the target build-tool directory to PATH when it carries one."""
    env = os.environ.copy()
    directories = [project_cfg.TOOL_BIN_DIR, platform_api.build_tool_bin_dir()]
    prefixes = [str(directory) for directory in directories if directory is not None]
    existing = env.get("PATH", "")
    if prefixes:
        env["PATH"] = os.pathsep.join([*prefixes, existing])
    return env


def _run_builds(
    targets: list[BuildTarget],
    foreground: bool = True,
    dry_run: bool = False,
    *,
    state_path: Path | None = None,
    runner: Callable[..., object] = subprocess.run,
    latest: bool = False,
) -> int:
    """Build each target where its source exists. Returns how many failed."""
    failed = 0
    rows: list[tuple[str, str, str]] = []
    for target in targets:
        argv = list(target.command) + (["--latest"] if latest and target.latest_flag else [])
        command = subprocess.list2cmdline(argv)
        if dry_run:
            print(f"[INFO] {target.name}: {command}  (cwd {target.cwd})", flush=True)
            continue
        commit = _source_commit(target)
        if commit is None and not target.clones_source:
            print(f"[FAIL] {target.name}: source missing", flush=True)
            failed += 1
            rows.append((target.name, "source missing", "-"))
            continue
        if commit is None:
            print(f"[SETUP] {target.name}: checkout missing; the build command creates it", flush=True)
        if not foreground:
            print(f"[BUILD] {target.name}: new terminal -> {command}", flush=True)
            _launch_detached(target, command, argv)
            rows.append((target.name, "detached", "-"))
            continue
        print(f"\n=== {target.name} ===\n{command}", flush=True)
        started = time.perf_counter()
        env = _build_env()
        try:
            runner(argv, cwd=target.cwd, check=True, timeout=BUILD_LIMIT_SECONDS, env=env)
        except subprocess.TimeoutExpired:
            print(f"[FAIL] {target.name}: build still running after {BUILD_LIMIT_SECONDS} s; stopped it", flush=True)
            failed += 1
            rows.append((target.name, "timeout", f"{time.perf_counter() - started:.1f} s"))
            continue
        except subprocess.CalledProcessError:
            failed += 1
            rows.append((target.name, "failed", f"{time.perf_counter() - started:.1f} s"))
            continue
        seconds = time.perf_counter() - started
        built_commit = _source_commit(target)
        if built_commit is None:
            print(f"[WARN] {target.name}: no checkout to record the build against", flush=True)
            rows.append((target.name, "ok, unrecorded", f"{seconds:.1f} s"))
            continue
        _record(target, built_commit, seconds, state_path, tuple(argv))
        rows.append((target.name, "ok", f"{seconds:.1f} s"))
    if not dry_run:
        print()
        print(render_table(rows, ("target", "result", "time")))
    return failed


def main(argv: list[str] | None = None) -> int:
    """a plain build leaves the deferred arms alone. Naming one with --only runs it."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", help="limit to these targets")
    parser.add_argument("--check", action="store_true", help="print the build status and stop (the default)")
    parser.add_argument("--build", action="store_true", help="run the selected builds")
    parser.add_argument(
        "--detach", action="store_true", help="open one new terminal per build instead of timing it here"
    )
    parser.add_argument("--dry-run", action="store_true", help="print the resolved commands and stop")
    parser.add_argument(
        "--latest", action="store_true", help="let fetching builds take the newest source, ignoring the cooldown window"
    )
    consent.flag(parser)
    args = parser.parse_args(argv)
    if args.check and args.build:
        parser.error("--check and --build are exclusive")
    selected = _targets(args.only)
    if not selected:
        parser.error(f"No build target matches {args.only!r}")
    if not args.build:
        _check(selected)
        return 0
    to_build = selected if args.only else _buildable(selected)
    if len(to_build) != len(selected):
        names = ", ".join(target.name for target in selected if target not in to_build)
        print(f"[NEXT] build deferred with --only {names}")
    if not to_build:
        print("[INFO] Nothing to build.")
        return 0
    if not args.dry_run and not consent.ask("Framework build", BUILD_SECONDS * len(to_build), args.yes):
        return 1
    return 1 if _run_builds(to_build, foreground=not args.detach, dry_run=args.dry_run, latest=args.latest) else 0


if __name__ == "__main__":
    raise SystemExit(main())
