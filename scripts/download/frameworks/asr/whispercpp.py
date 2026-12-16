"""Build the current upstream Whisper release for Vulkan."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from importlib import import_module
from pathlib import Path

from scripts.benchmarks.shared.paths import dated_run
from scripts.config import project_config as project_cfg
from scripts.download.frameworks import github, native_build
from scripts.download.frameworks.native_build import run as run
from scripts.download.frameworks.update_shared import UpdateError, replace_installation, staging_scope
from scripts.download.frameworks.update_types import ReleaseType, ToolSpec
from scripts.shared.execution_context import require_native_execution


def visual_studio_environment() -> dict[str, str]:
    return native_build.visual_studio_environment("asr/whispercpp")


def latest_source_tag(tool: ToolSpec) -> str:
    release = github.get_json(f"{github.API}/repos/{tool.repo}/releases/latest")
    linked = re.search(r"https://github\.com/ggml-org/whisper\.cpp/releases/tag/(b\d+)", release.get("body") or "")
    tag = linked.group(1) if linked else release["tag_name"]
    if not re.fullmatch(r"b\d+|v\d+\.\d+\.\d+", tag):
        raise UpdateError(f"Unexpected upstream source release tag: {tag}")
    return tag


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
    """Linux takes the Vulkan SDK and compiler chain from the environment as-is."""
    if not project_cfg.IS_WINDOWS:
        env = dict(os.environ)
        sdk = Path(env.get("VULKAN_SDK") or "/usr")
        if not (sdk / "bin" / project_cfg.exe_name("glslc")).is_file() or not (sdk / "lib" / "libvulkan.so").is_file():
            raise UpdateError("Set VULKAN_SDK to an installed Vulkan SDK with bin/glslc and lib/libvulkan.so")
        cmake = shutil.which("cmake", path=env.get("PATH"))
        ninja = shutil.which("ninja", path=env.get("PATH"))
        if not cmake or not ninja:
            raise UpdateError("CMake and Ninja are required on PATH")
        return env, cmake, ninja, sdk
    env = visual_studio_environment()
    sdk = Path(env.get("VULKAN_SDK", ""))
    if not (sdk / "Bin/glslc.exe").is_file():
        sdk = project_cfg.VULKAN_SDK_DIR
    if not (sdk / "Bin/glslc.exe").is_file() or not (sdk / "Lib/vulkan-1.lib").is_file():
        raise UpdateError("Set VULKAN_SDK to an installed Windows Vulkan SDK")
    cmake = shutil.which("cmake", path=env.get("PATH"))
    ninja = shutil.which("ninja", path=env.get("PATH"))
    if not cmake or not ninja:
        raise UpdateError("CMake and Ninja are required in the Visual Studio build environment")
    return env, cmake, ninja, sdk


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


def process(tool: ToolSpec, destination: Path, temporary: Path, check_only: bool, force: bool = False) -> bool:
    tag = latest_source_tag(tool)
    commit = github.get_json(f"{github.API}/repos/{tool.repo}/commits/{tag}")["sha"]
    marker = destination / ".build_manifest.json"
    current = _install_is_current(marker, commit, destination, force)
    print(f"[INFO] Whisper {tag}: {commit}; {'current' if current else 'update available'}", flush=True)
    if current or check_only:
        return not current
    logs = _logs()
    source = _checked_out_source(tool, tag, commit, logs)
    _compile_and_install(tool, tag, commit, source, destination, temporary, logs)
    return True


def _logs() -> Path:
    logs = dated_run(project_cfg.component("asr/whispercpp").logs_dir / "builds")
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
    print(f"[OK] {destination}", flush=True)


def build_tool() -> ToolSpec:
    """The catalog row that compiles Whisper locally."""
    asr_updates = import_module("scripts.download.frameworks.asr.updates")
    for tool in asr_updates.TOOLS:
        if tool.release_type is ReleaseType.NATIVE_BUILD:
            return tool
    raise UpdateError("No Whisper native-build entry in the framework catalog")


def newest_checkout(tool: ToolSpec) -> Path | None:
    """The newest local `source-<tag>` checkout, or None when the source was never cloned."""
    if not tool.source_checkout:
        return None
    additions = project_cfg.framework_install_dir(tool.source_checkout)
    checkouts = [path for path in additions.glob("source-*") if path.is_dir()]
    return max(checkouts, key=lambda path: path.stat().st_mtime, default=None)


def checkout_head(source: Path) -> str:
    return subprocess.check_output(
        ["git", "-c", f"safe.directory={source.as_posix()}", "-C", str(source), "rev-parse", "HEAD"],
        text=True,
        timeout=30,
    ).strip()


def build_checkout(tool: ToolSpec, destination: Path, temporary: Path) -> None:
    """Compile the newest checkout as it stands. No network call and no source move."""
    source = newest_checkout(tool)
    if source is None:
        raise UpdateError(
            f"No Whisper source checkout under {project_cfg.framework_install_dir(tool.source_checkout or '')}; "
            "run bat/windows/update_frameworks.bat --only asr/whispercpp/vulkan-build first"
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


def main(argv: list[str] | None = None) -> int:
    """Compile the newest Whisper checkout and install it, without checking upstream."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="compile the newest local checkout and install it")
    args = parser.parse_args(argv)
    tool = build_tool()
    if not args.build:
        print(f"[INFO] {tool.name}: add --build to compile its newest checkout")
        return 0
    destination = project_cfg.framework_install_dir(tool.name)
    cache = project_cfg.component("shared").cache_dir / "whisper_build"
    cache.mkdir(parents=True, exist_ok=True)
    try:
        with staging_scope(cache, prefix="whisper-") as folder:
            build_checkout(tool, destination, folder)
    except (UpdateError, subprocess.CalledProcessError) as error:
        print(f"[FAIL] Whisper build: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
