"""Build the current upstream Whisper release for Vulkan."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
from collections.abc import Callable
from importlib import import_module
from pathlib import Path
from typing import Any

from src.benchmarks.shared.paths import dated_run
from src.config import project_config as project_cfg
from src.config.trash import archive_path
from src.download.frameworks import github
from src.download.frameworks.update_shared import (
    UpdateError,
    UpdateHooks,
    raw_release_pages,
    release_too_young,
    replace_installation,
    staging_scope,
    within_cooldown,
)
from src.download.frameworks.update_types import ReleaseType, ToolSpec
from src.download.frameworks.windows.native_build import run as run
from src.shared.execution_context import require_native_execution
from src.shared.platform import api as platform_api


def _latest_release(tool: ToolSpec, *, get_json=None) -> dict[str, Any]:
    """The newest aged upstream release payload, tag and publish stamp together."""
    hooks = None if get_json is None else UpdateHooks(get_json=get_json)
    first: dict[str, Any] | None = None
    for page in raw_release_pages(tool, hooks=hooks):
        for release in page:
            if release.get("prerelease") is True:
                continue
            if first is None:
                first = release
            if not within_cooldown(tool, str(release.get("published_at", ""))):
                return release
    if first is None:
        raise UpdateError(f"{tool.name}: no release found")
    return first


def _source_tag(release: dict[str, Any]) -> str:
    """The source tag a release names in its body, or its own tag when it names none."""
    linked = re.search(r"https://github\.com/ggml-org/whisper\.cpp/releases/tag/(b\d+)", release.get("body") or "")
    tag = linked.group(1) if linked else release["tag_name"]
    if not re.fullmatch(r"b\d+|v\d+\.\d+\.\d+", tag):
        raise UpdateError(f"Unexpected upstream source release tag: {tag}")
    return tag


def _latest_source_tag(tool: ToolSpec, *, get_json=None) -> str:
    return _source_tag(_latest_release(tool, get_json=get_json))


def _install_is_current(marker: Path, commit: str, destination: Path, force: bool) -> bool:
    installed = json.loads(marker.read_text(encoding="utf-8")) if marker.is_file() else {}
    if not isinstance(installed, dict):
        raise ValueError("Expected a JSON object")
    return (
        not force
        and installed.get("source_commit") == commit
        and all(
            (destination / name).is_file()
            for name in (project_cfg.exe_name("whisper-cli"), project_cfg.exe_name("whisper-server"))
        )
    )


def _toolchain() -> tuple[dict[str, str], str, str, Path]:
    """Resolve the target's Vulkan SDK, compiler environment, CMake and Ninja."""
    module = platform_api.target_module("src.download.frameworks.speech.asr", "toolchain")
    return module.toolchain()


def _checked_out_source(tool: ToolSpec, tag: str, commit: str, logs: Path) -> Path:
    additions = project_cfg.framework_install_dir(tool.source_checkout)
    source = additions / f"source-{tag}"
    additions.mkdir(parents=True, exist_ok=True)
    if not source.exists():
        run(
            ["git", "clone", "--depth", "1", "--branch", tag, f"https://github.com/{tool.repo}.git", str(source)],
            logs / "clone.log",
        )
    actual = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True, timeout=30).strip()
    if actual != commit:
        raise UpdateError(f"Source checkout differs from release {tag}: {actual}")
    dirty = subprocess.check_output(["git", "-C", str(source), "diff", "--name-only"], text=True, timeout=30).strip()
    if dirty:
        raise UpdateError(f"Source has local changes; review before building: {dirty}")
    return source


def _configure_command(cmake: str, source: Path, build: Path, ninja: str) -> list[str]:
    return [
        cmake,
        "-S",
        str(source),
        "-B",
        str(build),
        "-G",
        "Ninja",
        f"-DCMAKE_MAKE_PROGRAM={ninja}",
        "-DCMAKE_BUILD_TYPE=Release",
        "-DGGML_VULKAN=ON",
        "-DGGML_CUDA=OFF",
        "-DGGML_HIP=OFF",
        "-DGGML_NATIVE=ON",
        "-DWHISPER_BUILD_TESTS=OFF",
        "-DWHISPER_BUILD_EXAMPLES=ON",
        "-DWHISPER_BUILD_SERVER=ON",
        "-DWHISPER_BUILD_IS_DEV=OFF",
    ]


def _staged_package(build: Path, temporary: Path, logs: Path) -> Path:
    staged = temporary / "vulkan-package"
    staged.mkdir()
    for file in (build / "bin").iterdir():
        if file.suffix.lower() in (".exe", ".dll"):
            shutil.copy2(file, staged / file.name)
    for name in (project_cfg.exe_name("whisper-cli"), project_cfg.exe_name("whisper-server"), "ggml-vulkan.dll"):
        if not (staged / name).is_file():
            raise UpdateError(f"Build is missing {name}; see {logs}")
    return staged


def _retire_old_build_trees(
    tool: ToolSpec,
    tag: str,
    *,
    additions: Path | None = None,
    archive: Callable[[Path, Path, str], Path | None] | None = None,
) -> list[Path]:
    """Move superseded `source-*` and `build-*-vulkan` trees under Whisper's additions to trash."""
    root = project_cfg.framework_install_dir(tool.source_checkout or "") if additions is None else additions
    save = archive_path if archive is None else archive
    keep = {f"source-{tag}", f"build-{tag}-vulkan"}
    retired: list[Path] = []
    if not root.is_dir():
        return retired
    for path in sorted(root.iterdir()):
        if not path.is_dir() or path.name in keep:
            continue
        if path.name.startswith("source-") or (path.name.startswith("build-") and path.name.endswith("-vulkan")):
            archived = save(path, root, f"superseded Whisper build tree; current tag {tag}")
            if archived is not None:
                retired.append(archived)
    return retired


def process(
    tool: ToolSpec,
    destination: Path,
    temporary: Path,
    check_only: bool,
    force: bool = False,
    *,
    get_json=None,
    allow_fresh: bool = False,
) -> bool:
    release = _latest_release(tool, get_json=get_json)
    tag = _source_tag(release)
    fetch_json = github.get_json if get_json is None else get_json
    commit = fetch_json(f"{github.API}/repos/{tool.repo}/commits/{tag}")["sha"]
    marker = destination / ".build_manifest.json"
    current = _install_is_current(marker, commit, destination, force)
    print(f"[INFO] Whisper {tag}: {commit}; {'current' if current else 'update available'}", flush=True)
    if current or check_only:
        return not current
    if not allow_fresh and release_too_young(tool, str(release.get("published_at", ""))):
        return False
    logs = _logs()
    source = _checked_out_source(tool, tag, commit, logs)
    _compile_and_install(tool, tag, commit, source, destination, temporary, logs)
    return True


def _logs() -> Path:
    logs = dated_run(project_cfg.component("speech/asr/whispercpp").logs_dir / "builds")
    logs.mkdir(parents=True)
    print(f"[LOGS] {logs}", flush=True)
    return logs


def _compile_and_install(
    tool: ToolSpec, tag: str, commit: str, source: Path, destination: Path, temporary: Path, logs: Path
) -> None:
    context = dict(require_native_execution("Whisper native build/install"))
    env, cmake, ninja, sdk = _toolchain()
    build = project_cfg.framework_install_dir(tool.source_checkout) / f"build-{tag}-vulkan"
    configure = _configure_command(cmake, source, build, ninja)
    run(configure, logs / "configure.log", env, 180)
    build_command = [cmake, "--build", str(build), "--target", "whisper-cli", "whisper-server", "--parallel", "6"]
    run(build_command, logs / "build.log", env)
    staged = _staged_package(build, temporary, logs)
    manifest = {
        "repository": f"https://github.com/{tool.repo}",
        "release_tag": tag,
        "source_commit": commit,
        "execution_context": context,
        "backend": "vulkan",
        "vulkan_sdk": str(sdk),
        "configure": configure,
        "build": build_command,
        "cmake_version": subprocess.check_output([cmake, "--version"], text=True).splitlines()[0],
    }
    (staged / ".build_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    replace_installation(staged, destination)
    manifest["files_sha256"] = {
        file.name: hashlib.sha256(file.read_bytes()).hexdigest()
        for file in destination.iterdir()
        if file.suffix.lower() in (".exe", ".dll")
    }
    manifest["logs"] = str(logs)
    (destination / ".build_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    retired = _retire_old_build_trees(tool, tag)
    if retired:
        print(f"[INFO] Retired {len(retired)} old Whisper build tree(s) to trash", flush=True)
    print(f"[OK] {destination}", flush=True)


def build_tool() -> ToolSpec:
    """The catalog row that compiles Whisper locally."""
    asr_updates = import_module("src.download.frameworks.speech.asr.updates")
    for tool in asr_updates.TOOLS:
        if tool.release_type is ReleaseType.NATIVE_BUILD:
            return tool
    raise UpdateError("No Whisper native-build entry in the framework catalog")


def newest_checkout(tool: ToolSpec, additions: Path | None = None) -> Path | None:
    """The newest local `source-<tag>` checkout, or None when the source was never cloned."""
    if not tool.source_checkout:
        return None
    if additions is None:
        additions = project_cfg.framework_install_dir(tool.source_checkout)
    checkouts = [path for path in additions.glob("source-*") if path.is_dir()]
    return max(checkouts, key=lambda path: path.stat().st_mtime, default=None)


def checkout_head(source: Path) -> str:
    return subprocess.check_output(
        ["git", "-c", f"safe.directory={source.as_posix()}", "-C", str(source), "rev-parse", "HEAD"],
        text=True,
        timeout=30,
    ).strip()


def _build_checkout(tool: ToolSpec, destination: Path, temporary: Path) -> None:
    """Compile the newest checkout as it stands. No network call and no source move."""
    source = newest_checkout(tool)
    if source is None:
        raise UpdateError(
            f"No Whisper source checkout under {project_cfg.framework_install_dir(tool.source_checkout or '')}; "
            "run scripts/windows/update_frameworks.bat --only asr/whispercpp/vulkan-build first"
        )
    dirty = subprocess.check_output(
        ["git", "-c", f"safe.directory={source.as_posix()}", "-C", str(source), "diff", "--name-only"],
        text=True,
        timeout=30,
    ).strip()
    if dirty:
        raise UpdateError(f"Source has local changes; review before building: {dirty}")
    tag = source.name.removeprefix("source-")
    _compile_and_install(tool, tag, checkout_head(source), source, destination, temporary, _logs())


def _latest_builder(tool: ToolSpec, destination: Path, temporary: Path) -> None:
    """Fetch and compile the newest release, ignoring the cooldown window."""
    process(tool, destination, temporary, False, force=True, allow_fresh=True)


def main(argv: list[str] | None = None, *, builder: Callable[[ToolSpec, Path, Path], None] = _build_checkout) -> int:
    """Compile the newest Whisper checkout and install it, without checking upstream unless --latest is given."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="compile the newest local checkout and install it")
    parser.add_argument(
        "--latest", action="store_true", help="fetch and compile the newest release, ignoring the cooldown window"
    )
    args = parser.parse_args(argv)
    tool = build_tool()
    if args.latest:
        builder = _latest_builder
    elif not args.build:
        print(f"[INFO] {tool.name}: add --build to compile its newest checkout")
        return 0
    destination = project_cfg.framework_install_dir(tool.name)
    cache = project_cfg.component("shared").cache_dir / "whisper_build"
    cache.mkdir(parents=True, exist_ok=True)
    try:
        with staging_scope(cache, prefix="whisper-") as folder:
            builder(tool, destination, folder)
    except (UpdateError, subprocess.CalledProcessError) as error:
        print(f"[FAIL] Whisper build: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
