"""Check and recompile every framework that has to be built by hand."""

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.download.frameworks.asr import whispercpp
from scripts.shared import consent
from scripts.shared.tables import render_table

# a source build is minutes of compiler work, so it asks before it starts
BUILD_SECONDS = 900
# a foreground build that outlives this bound is a hang, not a slow compiler
BUILD_LIMIT_SECONDS = 3600
# what each target last built, so a source update can be told apart from a current binary
BUILD_STATE = project_cfg.component("shared").cache_dir / "framework_builds.json"

HRX_ROOT = project_cfg.LLAMACPP_FRAMEWORK_DIR / "additions/hrx"
RDNA_SOURCE = project_cfg.LLAMACPP_FRAMEWORK_DIR / "rdna"


def _whisper_commit() -> str | None:
    """The commit of the checkout a Whisper build would compile."""
    source = whispercpp.newest_checkout(whispercpp.build_tool())
    return whispercpp.checkout_head(source) if source else None


@dataclass(frozen=True)
class BuildTarget:
    key: str
    label: str
    sources: tuple[Path, ...]
    binary: Path
    command: tuple[str, ...]
    cwd: Path
    note: str = ""
    # a deferred build only runs when it is named, so a plain build never starts a test arm
    deferred: bool = False
    # a target whose checkout is chosen at build time names its own commit instead of a fixed path
    commit: Callable[[], str | None] | None = None
    # the build command clones its own checkout, so a missing source is a starting point, not a fault
    clones_source: bool = False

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
        (sys.executable, "-m", "scripts.download.frameworks.llamacpp.hrx.build", "--install"),
        project_cfg.BASE_DIR,
        "builds the current checkouts without merging or applying the patch registry",
        deferred=True,
    ),
    BuildTarget(
        "rdna",
        "RDNA-boosts",
        (RDNA_SOURCE,),
        RDNA_SOURCE / "build" / "bin" / project_cfg.exe_name("llama-server"),
        (sys.executable, "-m", "scripts.download.frameworks.llamacpp.rdna_build", "--build-llamacpp-rdna"),
        project_cfg.BASE_DIR,
        clones_source=True,
    ),
    BuildTarget(
        "whisper",
        "Whisper Vulkan",
        (),
        project_cfg.framework_install_dir("asr/whispercpp/vulkan-build") / project_cfg.exe_name("whisper-cli"),
        (sys.executable, "-m", "scripts.download.frameworks.asr.whispercpp", "--build"),
        project_cfg.BASE_DIR,
        "compiles the newest source-b* checkout with the Vulkan SDK and Visual Studio tools",
        commit=_whisper_commit,
    ),
)


def targets(only: list[str] | None = None) -> list[BuildTarget]:
    return [target for target in TARGETS if not only or target.key in only]


def buildable(selected: list[BuildTarget]) -> list[BuildTarget]:
    """The targets a plain build runs. A deferred one waits until it is named."""
    return [target for target in selected if not target.deferred]


def _state() -> dict[str, dict[str, object]]:
    try:
        payload = json.loads(BUILD_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {key: value for key, value in payload.items() if isinstance(value, dict)}


def _save_state(state: dict[str, dict[str, object]]) -> None:
    try:
        BUILD_STATE.parent.mkdir(parents=True, exist_ok=True)
        BUILD_STATE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def source_commit(target: BuildTarget) -> str | None:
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


def status(target: BuildTarget) -> tuple[str, str | None, str | None]:
    """build state, source commit and last built time. One word a reader can act on."""
    commit = source_commit(target)
    if commit is None:
        return "source missing", None, None
    record = _state().get(target.key)
    built = str(record.get("built_at")) if record and record.get("built_at") else None
    if not target.binary.is_file():
        return "missing", commit, built
    if record is None:
        return "no record", commit, built
    if record.get("source_commit") != commit:
        return "stale", commit, built
    return "current", commit, built


def check(targets: list[BuildTarget]) -> None:
    rows = []
    for target in targets:
        state, commit, built = status(target)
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


def _record(target: BuildTarget, commit: str, seconds: float) -> None:
    state = _state()
    state[target.key] = {
        "source_commit": commit,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "seconds": round(seconds, 1),
        "command": list(target.command),
    }
    _save_state(state)


def _launch_detached(target: BuildTarget, command: str) -> None:
    if project_cfg.IS_WINDOWS:
        titled = (
            f"title {project_cfg.BASE_DIR.as_posix()} build: {target.name} && echo [BUILD] {target.name} && {command}"
        )
        subprocess.Popen(["cmd.exe", "/k", titled], cwd=target.cwd, creationflags=subprocess.CREATE_NEW_CONSOLE)
    else:
        subprocess.Popen(list(target.command), cwd=target.cwd, start_new_session=True)


def _build_env() -> dict[str, str]:
    env = os.environ.copy()
    if project_cfg.IS_WINDOWS:
        # lld-link finds mt.exe on PATH when it embeds a server manifest (the Avalon final link)
        env["PATH"] = str(project_cfg.RC_EXE.parent) + os.pathsep + env.get("PATH", "")
    return env


def run_builds(targets: list[BuildTarget], *, foreground: bool = True, dry_run: bool = False) -> int:
    """Build each target where its source exists. Returns how many failed."""
    failed = 0
    rows: list[tuple[str, str, str]] = []
    for target in targets:
        command = subprocess.list2cmdline(list(target.command))
        if dry_run:
            print(f"[INFO] {target.name}: {command}  (cwd {target.cwd})", flush=True)
            continue
        commit = source_commit(target)
        if commit is None and not target.clones_source:
            print(f"[FAIL] {target.name}: source missing", flush=True)
            failed += 1
            rows.append((target.name, "source missing", "-"))
            continue
        if commit is None:
            print(f"[SETUP] {target.name}: checkout missing; the build command creates it", flush=True)
        if not foreground:
            print(f"[BUILD] {target.name}: new terminal -> {command}", flush=True)
            _launch_detached(target, command)
            rows.append((target.name, "detached", "-"))
            continue
        print(f"\n=== {target.name} ===\n{command}", flush=True)
        started = time.perf_counter()
        env = _build_env()
        try:
            subprocess.run(list(target.command), cwd=target.cwd, check=True, timeout=BUILD_LIMIT_SECONDS, env=env)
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
        built_commit = source_commit(target)
        if built_commit is None:
            print(f"[WARN] {target.name}: no checkout to record the build against", flush=True)
            rows.append((target.name, "ok, unrecorded", f"{seconds:.1f} s"))
            continue
        _record(target, built_commit, seconds)
        rows.append((target.name, "ok", f"{seconds:.1f} s"))
    if not dry_run:
        print()
        print(render_table(rows, ("target", "result", "time")))
    return failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", help="limit to these targets")
    parser.add_argument("--check", action="store_true", help="print the build status and stop (the default)")
    parser.add_argument("--build", action="store_true", help="run the selected builds")
    parser.add_argument(
        "--detach", action="store_true", help="open one new terminal per build instead of timing it here"
    )
    parser.add_argument("--dry-run", action="store_true", help="print the resolved commands and stop")
    consent.flag(parser)
    args = parser.parse_args(argv)
    if args.check and args.build:
        parser.error("--check and --build are exclusive")
    selected = targets(args.only)
    if not selected:
        parser.error(f"No build target matches {args.only!r}")
    if not args.build:
        check(selected)
        return 0
    # a plain build leaves the deferred arms alone. Naming one with --only runs it
    to_build = selected if args.only else buildable(selected)
    if len(to_build) != len(selected):
        names = ", ".join(target.name for target in selected if target not in to_build)
        print(f"[INFO] Deferred, not built: {names} (name it with --only to run it)")
    if not to_build:
        print("[INFO] Nothing to build.")
        return 0
    if not args.dry_run and not consent.ask("Framework build", BUILD_SECONDS * len(to_build), args.yes):
        return 1
    return 1 if run_builds(to_build, foreground=not args.detach, dry_run=args.dry_run) else 0


if __name__ == "__main__":
    raise SystemExit(main())
