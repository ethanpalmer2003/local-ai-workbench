"""Report and update the host build prerequisites for both operating systems.

The default pass is a read-only report of installed CMake, Ninja, Vulkan SDK, TheRock ROCm and
Windows Visual Studio Build Tools against the newest release outside the shared aged-adoption
window. Explicit updates install or refresh only those rows that are missing or behind.
"""

import argparse
import os
from collections.abc import Callable
from dataclasses import dataclass

from src.download.frameworks import prerequisite_sources as sources
from src.download.frameworks.prerequisite_sources import SourceRuntime
from src.shared import consent
from src.shared.platform.linux import paths as linux_paths
from src.shared.platform.windows import paths as windows_paths
from src.shared.tables import render_table

UPDATE_SECONDS = 600
EXECUTABLES = ("cmake", "ninja")


@dataclass
class Prerequisite:
    """One host prerequisite with its report probes and explicit update action."""

    name: str
    current: Callable[[], str | None]
    latest: Callable[[], str | None]
    apply: Callable[[str], tuple[int, str]] | None = None


@dataclass
class Row:
    """One prerequisite report line."""

    name: str
    current: str
    latest: str
    status: str


def _paths_for(target: str):
    return windows_paths if target == "windows" else linux_paths


def _find_tool(name: str, runtime: SourceRuntime) -> str | None:
    local = runtime.tool_bin_dir / sources.exe_name(name, runtime.target)
    if local.is_file():
        return str(local)
    return runtime.which(name)


def _tool_version(name: str, runtime: SourceRuntime) -> str | None:
    executable = _find_tool(name, runtime)
    if executable is None:
        return None
    code, output = runtime.run([executable, "--version"])
    if code != 0:
        return None
    return sources.version_display(output)


def _vulkan_current(runtime: SourceRuntime) -> str | None:
    paths = _paths_for(runtime.target)
    root = paths.vulkan_sdk_dir(runtime.platform_dir, os.environ)
    if runtime.target == "windows":
        lib = root / "Lib" / "vulkan-1.lib"
        binary = root / "Bin" / "glslc.exe"
        if not binary.is_file() or not lib.is_file():
            return None
    else:
        binary = root / "bin" / "glslc"
        libs = list((root / "lib").glob("**/libvulkan.so*")) if (root / "lib").is_dir() else []
        if not binary.is_file() and runtime.which("glslc") is None:
            return None
        if not libs and runtime.which("glslc") is None:
            return None
        if not binary.is_file():
            return "system"
    return sources.version_display(root.name) or "system"


def _rocm_current(runtime: SourceRuntime) -> str | None:
    paths = _paths_for(runtime.target)
    root = paths.rocm_root(runtime.platform_dir, os.environ)
    if not root.exists():
        return None
    version = sources.therock_version(root)
    if version is not None:
        return version
    return sources.version_display(root.name)


def _visual_studio_current(runtime: SourceRuntime) -> str | None:
    paths = windows_paths.tool_paths()
    if not paths.vswhere_exe.is_file() or not paths.rc_exe.is_file():
        return None
    command = [
        str(paths.vswhere_exe),
        "-latest",
        "-products",
        "*",
        "-requires",
        "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
        "-property",
        "catalog_productDisplayVersion",
    ]
    code, output = runtime.run(command)
    if code != 0:
        return None
    return sources.version_display(output)


def _pypi_action(package: str, executable: str, runtime: SourceRuntime) -> Callable[[str], tuple[int, str]]:
    return lambda version: sources.install_pypi_binary(package, executable, version, runtime)


def _vulkan_action(runtime: SourceRuntime) -> Callable[[str], tuple[int, str]]:
    return lambda version: sources.install_vulkan(version, runtime)


def _rocm_action(runtime: SourceRuntime) -> Callable[[str], tuple[int, str]]:
    if runtime.target == "linux" and not linux_paths.therock_selected():
        return lambda version: sources.install_ubuntu_rocm(version, runtime)
    return _therock_action(runtime)


def _therock_action(runtime: SourceRuntime) -> Callable[[str], tuple[int, str]]:
    def install(version: str) -> tuple[int, str]:
        release = next((item for item in sources.therock_releases(runtime) if item.version == version), None)
        if release is None:
            return 1, f"TheRock ROCm {version} is not in the stable tarball index"
        return sources.install_therock(release, runtime)

    return install


def _visual_studio_action(runtime: SourceRuntime) -> Callable[[str], tuple[int, str]]:
    return lambda version: sources.visual_studio_update(version, runtime)


def _apt_candidate(package: str, runtime: SourceRuntime) -> str | None:
    code, output = runtime.run(["apt-cache", "policy", package])
    if code != 0:
        return None
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped.startswith("Candidate:"):
            continue
        value = stripped.split(":", 1)[1].strip()
        if not value or value == "(none)":
            return None
        value = value.split(":", 1)[1] if value.split(":", 1)[0].isdigit() else value
        return sources.version_display(value)
    return None


def _apt_action(package: str, runtime: SourceRuntime) -> Callable[[str], tuple[int, str]]:
    def install(_version: str) -> tuple[int, str]:
        code, output = runtime.run(["sudo", "apt-get", "install", "-y", package])
        return code, output

    return install


def _winget_version(package_id: str, runtime: SourceRuntime) -> str | None:
    code, output = runtime.run(["winget", "show", "--id", package_id, "--exact", "--source", "winget"])
    if code != 0:
        return None
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("Version:"):
            return sources.version_display(stripped.split(":", 1)[1])
    return None


def _winget_action(package_id: str, runtime: SourceRuntime) -> Callable[[str], tuple[int, str]]:
    command = [
        "winget",
        "install",
        "--id",
        package_id,
        "--exact",
        "--source",
        "winget",
        "--silent",
        "--accept-package-agreements",
        "--accept-source-agreements",
        "--upgrade",
    ]
    return lambda _version: runtime.run(command)


def _system_prerequisites(runtime: SourceRuntime) -> list[Prerequisite]:
    if runtime.target == "linux":
        return [
            Prerequisite(
                "Git",
                lambda: _tool_version("git", runtime),
                lambda: _apt_candidate("git", runtime),
                _apt_action("git", runtime),
            ),
            Prerequisite(
                "C++ compiler",
                lambda: _tool_version("g++", runtime),
                lambda: _apt_candidate("build-essential", runtime),
                _apt_action("build-essential", runtime),
            ),
            Prerequisite(
                "eSpeak NG",
                lambda: _tool_version("espeak-ng", runtime),
                lambda: _apt_candidate("espeak-ng", runtime),
                _apt_action("espeak-ng", runtime),
            ),
        ]
    return [
        Prerequisite(
            "Git",
            lambda: _tool_version("git", runtime),
            lambda: _winget_version("Git.Git", runtime),
            _winget_action("Git.Git", runtime),
        )
    ]


def _rocm_latest(runtime: SourceRuntime) -> str | None:
    if runtime.target == "linux" and not linux_paths.therock_selected():
        return _apt_candidate("hipcc", runtime)
    release = sources.therock_latest(runtime)
    return release.version if release else None


def _prerequisites(runtime: SourceRuntime) -> list[Prerequisite]:
    rows = [
        Prerequisite(
            "CMake",
            lambda: _tool_version("cmake", runtime),
            lambda: sources.pypi_latest("cmake", runtime),
            _pypi_action("cmake", "cmake", runtime),
        ),
        Prerequisite(
            "Ninja",
            lambda: _tool_version("ninja", runtime),
            lambda: sources.pypi_latest("ninja", runtime),
            _pypi_action("ninja", "ninja", runtime),
        ),
        Prerequisite(
            "Vulkan SDK",
            lambda: _vulkan_current(runtime),
            lambda: sources.vulkan_latest(runtime),
            _vulkan_action(runtime),
        ),
        Prerequisite("ROCm SDK", lambda: _rocm_current(runtime), lambda: _rocm_latest(runtime), _rocm_action(runtime)),
    ]
    if runtime.target == "windows":
        rows.append(
            Prerequisite(
                "Visual Studio Build Tools",
                lambda: _visual_studio_current(runtime),
                lambda: sources.visual_studio_latest(runtime),
                _visual_studio_action(runtime),
            )
        )
    rows.extend(_system_prerequisites(runtime))
    return rows


def _row(prerequisite: Prerequisite) -> Row:
    current = prerequisite.current()
    if current is None:
        latest = prerequisite.latest() or ""
        return Row(prerequisite.name, "not installed", latest or "-", "missing")
    current_version = sources.version_tuple(current)
    if current_version is None:
        return Row(prerequisite.name, current, "-", "current")
    latest = prerequisite.latest()
    if latest is None:
        return Row(prerequisite.name, current, "unavailable", "unknown")
    latest_version = sources.version_tuple(latest)
    if latest_version is None:
        return Row(prerequisite.name, current, "unavailable", "unknown")
    if latest_version > current_version:
        return Row(prerequisite.name, current, latest, "available")
    return Row(prerequisite.name, current, "-", "current")


def check(*, runtime: SourceRuntime | None = None) -> list[Row]:
    """Report the host prerequisites without installing anything."""
    active = SourceRuntime() if runtime is None else runtime
    print("\n=== PREREQUISITES ===")
    rows: list[Row] = []
    view: list[tuple[str, str, str, str]] = []
    for prerequisite in _prerequisites(active):
        row = _row(prerequisite)
        rows.append(row)
        view.append((row.name, row.current, row.latest, row.status))
    print(render_table(view, ("prerequisite", "current", "latest", "status")))
    return rows


def apply(rows: list[Row], *, runtime: SourceRuntime | None = None) -> bool:
    """Install missing prerequisites and update behind ones explicitly requested by the caller."""
    active = SourceRuntime() if runtime is None else runtime
    selected = [row for row in rows if row.status in {"available", "missing"}]
    if not selected:
        return False
    print("\n=== UPDATING PREREQUISITES ===")
    actions = {item.name: item for item in _prerequisites(active)}
    failed = False
    for row in selected:
        prerequisite = actions.get(row.name)
        if prerequisite is None or prerequisite.apply is None:
            print(f"[WARN] - {row.name} has no automatic update action")
            continue
        version = row.latest if row.latest != "-" else ""
        if not version:
            print(f"[FAIL] Status: FAILED; {row.name} has no installable target version")
            failed = True
            continue
        code, output = prerequisite.apply(version)
        if output.strip():
            print("\n".join(output.splitlines()[-8:]))
        if code != 0:
            print(f"[FAIL] Status: FAILED; {row.name} update exited {code}")
            failed = True
            continue
        label = "INSTALLED" if row.status == "missing" else "UPDATED"
        print(f"[INFO] Status: {label} {row.name} -> {version}")
    return failed


def main(argv: list[str] | None = None, *, runtime: SourceRuntime | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update", action="store_true", help="install or update behind prerequisites")
    consent.flag(parser)
    args = parser.parse_args(argv)
    if args.update and not consent.ask("Prerequisite update", UPDATE_SECONDS, args.yes):
        return 1
    rows = check(runtime=runtime)
    if not args.update:
        return 0
    return int(apply(rows, runtime=runtime))


if __name__ == "__main__":
    raise SystemExit(main())
