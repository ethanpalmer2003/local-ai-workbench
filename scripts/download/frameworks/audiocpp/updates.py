"""AudioCpp releases and HIP build handlers."""

import argparse
import fnmatch
import json
import os
import re
import shutil
import subprocess
import time
from importlib import import_module
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.trash import trash_path
from scripts.download.frameworks import update_shared as shared
from scripts.download.frameworks import update_types as cfg
from scripts.download.frameworks.update_types import ReleaseType, ToolSpec
from scripts.shared.tables import render_fields


def legacy_asset(directory: Path) -> str | None:
    readme = directory / "README-HIP.txt"
    if not readme.is_file():
        return None
    match = re.search(r"Windows HIP package \((rocm\d+\.\d+)\)", readme.read_text(encoding="utf-8"))
    return f"audiocpp-bin-win-hip-{match.group(1)}-x64.zip" if match else None


TOOLS = [
    ToolSpec(
        "audiocpp/vulkan",
        "audiocpp_server.exe",
        ReleaseType.DATE,
        repo="0xShug0/audio.cpp",
        # If the default Vulkan build fails on this CPU, switch to the portable asset pattern.
        asset_pattern=r"audio-.*-bin-windows-x64-vulkan\.zip$",
    ),
    ToolSpec(
        "audiocpp/rocm",
        "audiocpp_server.exe",
        ReleaseType.DATE,
        repo="0xShug0/audio.cpp",
        # - the rocblas variant bundles the rocBLAS kernels this GPU needs; the plain -test zip omits them
        asset_pattern=r"^audio-.*-bin-windows-x64-rocm[\d.]+-rocblas-test\.zip$",
    ),
    ToolSpec(
        "audiocpp/additions/espeak-ng",
        "eSpeak NG/libespeak-ng.dll",
        ReleaseType.DATE,
        repo="espeak-ng/espeak-ng",
        # - the project publishes one Windows package; msiexec unpacks it without installing anything
        asset_pattern=r"^espeak-ng\.msi$",
    ),
    ToolSpec("audiocpp/additions/mecab", "libmecab.dll", ReleaseType.PYPI, package="mecab-python3"),
    ToolSpec(
        name=project_cfg.AUDIOCPP_ROCM_LEGACY_DIR.relative_to(project_cfg.FRAMEWORKS_DIR).as_posix(),
        repo="IIIIIllllIIIIIlllll/audio.cpp",
        exe="audiocpp_cli.exe",
        asset_pattern=r"^audiocpp-bin-win-hip-rocm7\.1-x64\.zip$",
        release_type=ReleaseType.DATE,
        in_use=False,
        deferred_reason="ROCm 7.1 package, older than the 10.2 HIP build kept here",
    ),
    ToolSpec(
        name=project_cfg.AUDIOCPP_ROCM_BUILD_DIR.relative_to(project_cfg.FRAMEWORKS_DIR).as_posix(),
        exe="audiocpp_server.exe",
        release_type=ReleaseType.BUILD,
        repo="0xShug0/audio.cpp",
        branch="main",
        source_checkout="audiocpp/additions/source",
        gpu_targets="gfx1101",
        in_use=False,
        deferred_reason="self-built HIP arm; run bat/build_frameworks.bat --only audiocpp to test it",
    ),
]


def extract_espeak(asset: shared.Asset, destination: Path, temporary: Path, _exe: str) -> None:
    """Unpack eSpeak NG's MSI and keep the DLL and its data, which is what AudioCpp loads."""
    package = shared.download_asset(asset, temporary)
    extracted = temporary / "espeak"
    extracted.mkdir()
    result = subprocess.run(
        ["msiexec.exe", "/a", str(package), "/qn", f"TARGETDIR={extracted}"],
        capture_output=True,
        text=True,
        check=False,
    )
    source = extracted / "eSpeak NG"
    if result.returncode != 0 or not (source / "libespeak-ng.dll").is_file():
        raise shared.UpdateError(f"eSpeak NG did not unpack a usable DLL (msiexec {result.returncode}): {source}")
    installed = destination / "eSpeak NG"
    if installed.is_dir():
        shared.archive_path(installed, project_cfg.FRAMEWORKS_DIR)
    shutil.copytree(source, installed)


def process_pypi(
    tool: ToolSpec, destination: Path, temporary: Path, check_only: bool, summary: shared.UpdateSummary | None
) -> None:
    """Compare a PyPI distribution's newest Windows wheel with the version recorded here."""
    setup_mecab = import_module("scripts.download.frameworks.audiocpp.setup_mecab")
    version, wheel = setup_mecab.latest_wheel(tool.package or "")
    installed = setup_mecab.installed_version(destination)
    print(render_fields((("Local version", installed or "NOT INSTALLED"), ("Latest version", version))))
    needed = installed != version
    if summary is not None:
        summary.record(tool, "available" if needed else "current")
    if not needed:
        print("Status: UP TO DATE")
        return
    print("Status: UPDATE AVAILABLE")
    if not check_only:
        setup_mecab.install(wheel, destination, version)
        print("Status: UPDATED")


def find_audiocpp_rocm_path() -> Path:
    configured = os.environ.get("AUDIOCPP_ROCM_PATH")
    candidates = [Path(configured)] if configured else []
    installed = project_cfg.AMD_ROCM_PROGRAM_ROOT
    if installed.is_dir():
        candidates.extend(sorted(installed.iterdir(), reverse=True))
    candidates.append(project_cfg.ROCM_SDK_BIN_DIR.parent)
    for candidate in candidates:
        if not candidate.is_dir():
            continue
        if any(
            (candidate / subpath).is_file() for subpath in (Path("bin/clang++.exe"), Path("lib/llvm/bin/clang++.exe"))
        ):
            return candidate.resolve()
    raise shared.UpdateError("ROCm HIP SDK/Clang was not found. Set AUDIOCPP_ROCM_PATH to its root directory.")


def find_audiocpp_vs_tools() -> tuple[Path, Path, Path]:
    vswhere = project_cfg.VSWHERE_EXE
    if not vswhere.is_file():
        raise shared.UpdateError("vswhere.exe was not found; install Visual Studio Build Tools with C++ support.")
    result = subprocess.run(
        [
            str(vswhere),
            "-latest",
            "-products",
            "*",
            "-requires",
            "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
            "-property",
            "installationPath",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    installation = Path(result.stdout.strip())
    vcvars = installation / "VC/Auxiliary/Build/vcvarsall.bat"
    msvc_dir = installation / "VC/Tools/MSVC"
    toolset = project_cfg.MSVC_VERSION.rsplit(".", 1)[0]
    compatible_toolsets = sorted(msvc_dir.glob(toolset + ".*"), reverse=True) if msvc_dir.is_dir() else []
    cmake_dir = installation / "Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin"
    ninja_dir = installation / "Common7/IDE/CommonExtensions/Microsoft/CMake/Ninja"
    if not vcvars.is_file() or not compatible_toolsets:
        raise shared.UpdateError(
            f"AudioCpp HIP builds require Visual Studio's MSVC {toolset} toolset and vcvarsall.bat."
        )
    if not (cmake_dir / "cmake.exe").is_file() or not (ninja_dir / "ninja.exe").is_file():
        raise shared.UpdateError("Visual Studio CMake and Ninja components are required for the AudioCpp HIP build.")
    return (vcvars, cmake_dir, ninja_dir)


def audiocpp_rocm_version(rocm_path: Path) -> str:
    for marker in (rocm_path / "bin/.hipVersion", rocm_path / ".hipVersion"):
        if marker.is_file():
            value = marker.read_text(encoding="utf-8", errors="replace").strip()
            if value:
                return value
    return rocm_path.name


def ensure_audiocpp_not_running(dest_dir: Path) -> None:
    shared.stop_installation_processes(dest_dir)


HIP_EXECUTABLES = ("audiocpp_server.exe", "audiocpp_cli.exe")
HIP_DLL_PATTERNS = (
    "amdhip64*.dll",
    "amd_comgr*.dll",
    "hipblas.dll",
    "libhipblas.dll",
    "hipblaslt.dll",
    "libhipblaslt.dll",
    "rocblas.dll",
)
HIP_DLL_GROUPS = (
    ("amdhip64",),
    ("amd_comgr",),
    ("hipblas.dll", "libhipblas.dll"),
    ("hipblaslt.dll", "libhipblaslt.dll"),
    ("rocblas.dll",),
)
HIP_KERNEL_FOLDERS = ("rocblas", "hipblaslt")


def _copy_executables(build_bin: Path, staged: Path) -> None:
    for exe in HIP_EXECUTABLES:
        source_exe = build_bin / exe
        if not source_exe.is_file():
            raise shared.UpdateError(f"HIP build did not produce {source_exe}")
        shutil.copy2(source_exe, staged / exe)


def _copy_runtime_dlls(runtime_bin: Path, staged: Path) -> set[str]:

    copied: set[str] = set()
    for pattern in HIP_DLL_PATTERNS:
        matches = sorted(
            (path for path in runtime_bin.rglob("*.dll") if fnmatch.fnmatch(path.name.lower(), pattern.lower())),
            key=lambda path: (len(path.parts), str(path).lower()),
        )
        if matches and matches[0].name.lower() not in copied:
            shutil.copy2(matches[0], staged / matches[0].name)
            copied.add(matches[0].name.lower())
    return copied


def _require_runtime_dlls(copied: set[str]) -> None:
    for group in HIP_DLL_GROUPS:
        if not any(
            filename.startswith(name) if name.startswith("amd") else filename == name
            for filename in copied
            for name in group
        ):
            raise shared.UpdateError(f"ROCm package is missing a required runtime DLL: {' or '.join(group)}")


def _copy_kernel_folders(runtime_bin: Path, staged: Path) -> None:
    for folder in HIP_KERNEL_FOLDERS:
        source_folder = runtime_bin / folder
        if not source_folder.is_dir():
            raise shared.UpdateError(f"ROCm package is missing its {folder} kernel directory")
        shutil.copytree(source_folder, staged / folder)


def _copy_crt_libraries(staged: Path) -> None:
    previous_hip = project_cfg.AUDIOCPP_ROCM_LEGACY_DIR
    if not previous_hip.is_dir():
        previous_hip = project_cfg.FRAMEWORKS_DIR / "audiocpp"
    for name in ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        crt = previous_hip / name
        if crt.is_file():
            shutil.copy2(crt, staged / name)


def package_audiocpp_hip(source_dir: Path, rocm_path: Path, staged: Path, manifest: dict[str, str]) -> None:
    build_bin = source_dir / "build/audiocpp-rocm-therock-10.2-hip-7.17-gfx1101/bin"
    runtime_bin = rocm_path / "bin"
    _copy_executables(build_bin, staged)
    _require_runtime_dlls(_copy_runtime_dlls(runtime_bin, staged))
    _copy_kernel_folders(runtime_bin, staged)
    _copy_crt_libraries(staged)
    (staged / "README-HIP.txt").write_text(
        f"audio.cpp Windows HIP build\nUpstream commit: {manifest['source_commit']}\nROCm: {manifest['rocm_version']}\nGPU targets: {manifest['gpu_targets']}\n",
        encoding="utf-8",
    )
    (staged / ".build_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def install_audiocpp_hip(staged: Path, dest_dir: Path) -> None:
    ensure_audiocpp_not_running(dest_dir)
    backup: Path | None = None
    if dest_dir.exists():
        backup = trash_path(f"audiocpp-hip-build-{time.strftime('%Y%m%d-%H%M%S')}")
        suffix = 1
        while backup.exists():
            backup = trash_path(f"audiocpp-hip-build-{time.strftime('%Y%m%d-%H%M%S')}-{suffix}")
            suffix += 1
        shutil.move(str(dest_dir), str(backup))
    try:
        dest_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staged), str(dest_dir))
    except Exception:
        if backup and backup.exists() and (not dest_dir.exists()):
            shutil.move(str(backup), str(dest_dir))
        raise


def _require_clean_source(source_dir: Path) -> None:
    if not source_dir.exists():
        return
    command = ["git", "-c", f"safe.directory={source_dir.as_posix()}", "-C", str(source_dir)]
    dirty = subprocess.run([*command, "status", "--porcelain"], capture_output=True, text=True, check=True)
    if dirty.stdout.strip():
        raise shared.UpdateError(f"AudioCpp source checkout has local changes; review it before building: {source_dir}")


def _local_commit(source_dir: Path) -> str:
    """The commit already checked out; a build never moves the source."""
    if not source_dir.is_dir():
        raise shared.UpdateError(
            f"AudioCpp source checkout is missing; update audiocpp/additions/source first: {source_dir}"
        )
    result = subprocess.run(
        ["git", "-c", f"safe.directory={source_dir.as_posix()}", "-C", str(source_dir), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def _resolve_commit(
    tool: cfg.ToolSpec, source_tool: cfg.ToolSpec, source_dir: Path, latest: str, check_only: bool
) -> str:
    if check_only:
        shared.process_source(source_tool, source_dir, True)
        return latest
    commit = shared.process_source(source_tool, source_dir, False)
    if commit != latest:
        raise shared.UpdateError(
            "AudioCpp checkout did not land on the latest upstream commit; check for local commits or a concurrent upstream "
            "update before building."
        )
    return commit


def process_audiocpp_hip(
    tool: cfg.ToolSpec, dest_dir: Path, tmp_dir: Path, check_only: bool, *, update_source: bool = True
) -> bool:
    """Compile the HIP package from `source_checkout`; `update_source` off builds the current commit.

    The updater refreshes the checkout first. A standalone build leaves it alone, so the recorded
    commit is the one the binary came from.
    """
    if not tool.repo or not tool.source_checkout or (not tool.gpu_targets):
        raise shared.UpdateError("AudioCpp HIP build entry is missing its source or GPU target configuration")
    source_dir = project_cfg.framework_install_dir(tool.source_checkout)
    source_tool = cfg.ToolSpec(
        name=tool.name, exe="", release_type=cfg.ReleaseType.SOURCE, repo=tool.repo, branch=tool.branch
    )
    _require_clean_source(source_dir)
    if update_source:
        latest_commit = shared.github.get_json(f"{shared.github.API}/repos/{tool.repo}/commits/{tool.branch}")["sha"]
        commit = _resolve_commit(tool, source_tool, source_dir, latest_commit, check_only)
    else:
        commit = _local_commit(source_dir)
    rocm_path = find_audiocpp_rocm_path()
    rocm_version = audiocpp_rocm_version(rocm_path)
    manifest = {
        "repository": f"https://github.com/{tool.repo}",
        "source_commit": commit,
        "rocm_path": str(rocm_path),
        "rocm_version": rocm_version,
        "gpu_targets": tool.gpu_targets,
    }
    installed_manifest = dest_dir / ".build_manifest.json"
    installed = json.loads(installed_manifest.read_text(encoding="utf-8")) if installed_manifest.is_file() else None
    if installed == manifest and (dest_dir / tool.exe).is_file() and (dest_dir / "audiocpp_cli.exe").is_file():
        print(f"Status: UP TO DATE (source {commit[:12]}, ROCm {rocm_version})")
        return False
    print(f"ROCm root     : {rocm_path}")
    print(f"ROCm version  : {rocm_version}")
    print(f"GPU targets   : {tool.gpu_targets}")
    print(f"Built commit  : {(installed.get('source_commit', 'UNKNOWN') if installed else 'UNKNOWN')}")
    print(f"Latest commit : {commit}")
    if check_only:
        print("Status: HIP BUILD AVAILABLE")
        return True
    if not source_dir.is_dir():
        raise shared.UpdateError(f"AudioCpp source checkout was not created: {source_dir}")
    git = ["git", "-c", f"safe.directory={source_dir.as_posix()}", "-C", str(source_dir)]
    submodules = subprocess.run(
        [*git, "submodule", "update", "--init", "--recursive"], capture_output=True, text=True, check=False
    )
    for line in shared.without_submodule_noise(submodules.stderr or "").splitlines():
        print(line)
    if submodules.returncode:
        raise shared.UpdateError(f"AudioCpp submodules did not update: {submodules.stderr.strip()[-400:]}")
    vcvars, cmake_dir, ninja_dir = find_audiocpp_vs_tools()
    build_script = source_dir / "scripts/build_windows_hip.ps1"
    if not build_script.is_file():
        raise shared.UpdateError(f"Upstream HIP build script not found: {build_script}")
    build_dir = "build/audiocpp-rocm-therock-10.2-hip-7.17-gfx1101"
    powershell = shutil.which("powershell.exe") or "powershell.exe"
    common = (
        f'-NoProfile -ExecutionPolicy Bypass -File "{build_script}" -RocmPath "{rocm_path}" '
        f'-GpuTargets "{tool.gpu_targets}" -BuildDir "{build_dir}" -NoNativeCpu -DeploymentBuild'
    )
    batch_file = tmp_dir / "build-audiocpp-hip.cmd"
    batch_file.write_text(
        "\n".join(
            (
                "@echo off",
                f'call "{vcvars}" x64 -vcvars_ver=14.44 >nul',
                "if errorlevel 1 exit /b %errorlevel%",
                f'set "PATH={cmake_dir};{ninja_dir};%PATH%"',
                f'"{powershell}" {common} -Target audiocpp_server',
                "if errorlevel 1 exit /b %errorlevel%",
                f'"{powershell}" {common} -Target audiocpp_cli',
                "exit /b %errorlevel%",
                "",
            )
        ),
        encoding="utf-8",
    )
    print("Status: BUILDING UPSTREAM AUDIOCPP HIP PACKAGE")
    device_lib_path = rocm_path / "lib/llvm/amdgcn/bitcode"
    if not (device_lib_path / "ocml.bc").is_file() or not (device_lib_path / "ockl.bc").is_file():
        raise shared.UpdateError(f"ROCm device libraries were not found under {device_lib_path}")
    build_env = os.environ.copy()
    build_env["HIP_DEVICE_LIB_PATH"] = str(device_lib_path)
    subprocess.run(["cmd.exe", "/d", "/c", str(batch_file)], cwd=source_dir, env=build_env, check=True)
    staged = tmp_dir / "audiocpp-hip-stage"
    staged.mkdir()
    package_audiocpp_hip(source_dir, rocm_path, staged, manifest)
    install_audiocpp_hip(staged, dest_dir)
    print(f"Status: HIP BUILD INSTALLED (source {commit[:12]}, ROCm {rocm_version})")
    return True


def process_tool(
    tool: ToolSpec, destination: Path, temporary: Path, check_only: bool, summary: shared.UpdateSummary | None
) -> None:
    needed = process_audiocpp_hip(tool, destination, temporary, check_only)
    if summary is not None:
        summary.record(tool, "available" if needed else "current")


def hip_build_tool() -> ToolSpec:
    """The catalog row that compiles the HIP package."""
    for tool in TOOLS:
        if tool.release_type is ReleaseType.BUILD:
            return tool
    raise shared.UpdateError("No AudioCpp HIP build entry in the framework catalog")


def main(argv: list[str] | None = None) -> int:
    """Compile and install the HIP package from the checkout as it stands."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="compile and install the HIP package")
    args = parser.parse_args(argv)
    tool = hip_build_tool()
    if not args.build:
        print(f"{tool.name}: add --build to compile it")
        return 0
    destination = project_cfg.framework_install_dir(tool.name)
    cache = project_cfg.component("shared").cache_dir / "audiocpp_hip_build"
    cache.mkdir(parents=True, exist_ok=True)
    try:
        with shared.staging_scope(cache, prefix="audiocpp-hip-") as folder:
            process_audiocpp_hip(tool, destination, folder, check_only=False, update_source=False)
    except (shared.UpdateError, subprocess.CalledProcessError) as error:
        print(f"[FAIL] AudioCpp HIP build: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
