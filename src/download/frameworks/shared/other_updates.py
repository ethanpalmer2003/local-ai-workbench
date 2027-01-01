"""Other framework catalog and delegated/package update handlers."""

import base64
import hashlib
import json
import os
import shutil
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psutil
import requests
import yaml

from src.config import project_config as project_cfg
from src.config.coding_agent.pi import packages as pi_packages
from src.download.frameworks import update_shared as shared
from src.download.frameworks import update_types as cfg
from src.download.frameworks.js_installs import install_exact
from src.download.frameworks.shared.other_batches import GITHUB_REMOTE as GITHUB_REMOTE
from src.download.frameworks.shared.other_batches import MIRROR_NAME as MIRROR_NAME
from src.download.frameworks.shared.other_batches import RELAUNCH_NAME as RELAUNCH_NAME
from src.download.frameworks.shared.other_batches import SAGE_WHEELS as SAGE_WHEELS
from src.download.frameworks.shared.other_batches import TORCH_LINE as TORCH_LINE
from src.download.frameworks.shared.other_batches import UPDATER_COMPLETE as UPDATER_COMPLETE
from src.download.frameworks.shared.other_batches import UPDATER_NODE as UPDATER_NODE
from src.download.frameworks.shared.other_batches import UPDATER_SELF_DELETE as UPDATER_SELF_DELETE
from src.download.frameworks.shared.other_batches import _aged_wheel as _aged_wheel
from src.download.frameworks.shared.other_batches import _AgedPipUnavailableError as _AgedPipUnavailableError
from src.download.frameworks.shared.other_batches import _checkout_drift as _checkout_drift
from src.download.frameworks.shared.other_batches import _checkout_repo as _checkout_repo
from src.download.frameworks.shared.other_batches import _core_is_current as _core_is_current
from src.download.frameworks.shared.other_batches import _finish_batch_state as _finish_batch_state
from src.download.frameworks.shared.other_batches import _install_vendor_node as _install_vendor_node
from src.download.frameworks.shared.other_batches import _patch_updater as _patch_updater
from src.download.frameworks.shared.other_batches import _prepare_mirror as _prepare_mirror
from src.download.frameworks.shared.other_batches import _prepare_pip_constraints as _prepare_pip_constraints
from src.download.frameworks.shared.other_batches import _print_batch_fields as _print_batch_fields
from src.download.frameworks.shared.other_batches import _pull_drift as _pull_drift
from src.download.frameworks.shared.other_batches import _report_drift as _report_drift
from src.download.frameworks.shared.other_batches import _run_bat_update as _run_bat_update
from src.download.frameworks.shared.other_batches import _run_updater as _run_updater
from src.download.frameworks.shared.other_batches import (
    _self_deleted_after_completion as _self_deleted_after_completion,
)
from src.download.frameworks.shared.other_batches import _update_sageattention as _update_sageattention
from src.download.frameworks.shared.other_batches import _update_vendor_nodes as _update_vendor_nodes
from src.download.frameworks.shared.other_batches import _vendor_batch_state as _vendor_batch_state
from src.download.frameworks.shared.other_batches import checkout_drift as checkout_drift
from src.download.frameworks.shared.other_batches import managed_nodes as managed_nodes
from src.download.frameworks.shared.other_batches import process_bat as process_bat
from src.download.frameworks.shared.other_batches import pull_checkout as pull_checkout
from src.download.frameworks.update_types import ReleaseType, ToolSpec
from src.shared.platform import api as platform_api
from src.shared.platform.executables import same_executable_name, which_executable
from src.shared.tables import render_fields

__all__ = [
    "app_running",
    "benchmark_tools",
    "checkout_drift",
    "download_feed_installer",
    "feed_details",
    "install_codex",
    "install_desktop",
    "install_lemonade",
    "install_koboldcpp",
    "installed_desktop_version",
    "managed_nodes",
    "pi_tools",
    "process_bat",
    "process_desktop",
    "process_js_package",
    "process_tool",
    "process_uv_tool",
    "pull_checkout",
    "stop_app",
]

_SPEC = platform_api.target_module("src.download.frameworks", "download_specs").OTHER


def pi_tools(config: dict[str, Any] | None = None) -> tuple[ToolSpec, ...]:
    return (
        ToolSpec(pi_packages.INSTALL_NAME, "", ReleaseType.NPM, package=pi_packages.manifest(config)["core_package"]),
        *(
            ToolSpec(pi_packages.INSTALL_NAME, "", ReleaseType.NPM, package=item.package, in_use=item.enabled)
            for item in pi_packages.extensions(include_disabled=True, config=config)
        ),
    )


def benchmark_tools() -> tuple[ToolSpec, ...]:
    """review tools rather than engines: one row each, checked with the rest, and installable.

      alone with `--only benchmarks/jscpd`. Inactive entries are dropped before --only, so a
      parked row could never be installed.

    the Electron bundle opens a window instead of answering --version, and its own `version`
      file is the Electron version, so the release recorded at install is the comparable value
    """
    return (
        ToolSpec(
            "benchmarks/aider-polyglot",
            "",
            ReleaseType.SNAPSHOT,
            repo="Aider-AI/polyglot-benchmark",
            group="benchmarks",
        ),
        ToolSpec("benchmarks/club-rdna16", "", ReleaseType.SNAPSHOT, repo="5p00kyy/club-rdna16", group="benchmarks"),
        ToolSpec(
            "benchmarks/speed-bench",
            "speed_bench.py",
            ReleaseType.SNAPSHOT,
            repo="ggml-org/llama.cpp",
            branch="master",
            source_path="tools/server/bench/speed-bench",
            group="benchmarks",
        ),
        ToolSpec(
            "benchmarks/jscpd",
            project_cfg.exe_name("jscpd"),
            ReleaseType.RELEASE,
            repo="kucherenko/jscpd",
            asset_pattern=_SPEC["jscpd"],
            group="review",
        ),
        ToolSpec(
            "benchmarks/codecharta",
            project_cfg.exe_name("codecharta-visualization"),
            ReleaseType.RELEASE,
            repo="MaibornWolff/codecharta",
            asset_pattern=_SPEC["codecharta"],
            marker_version=True,
            group="review",
        ),
        ToolSpec("benchmarks/typescript", "", ReleaseType.NPM, package="typescript", group="review"),
    )


TOOLS = [
    ToolSpec(
        name="lemonade_server",
        repo="lemonade-sdk/lemonade",
        exe="bin/" + project_cfg.exe_name("lemonade"),
        asset_pattern=_SPEC["lemonade_server"],
        release_type=ReleaseType.RELEASE,
        version_regex=r"(\d+\.\d+\.\d+)",
        version_prefix="v",
        in_use=_SPEC["lemonade_in_use"],
        deferred_reason=_SPEC["lemonade_deferred"],
    ),
    ToolSpec(
        "avalon",
        "build/bin/" + project_cfg.exe_name("llama-server"),
        ReleaseType.SOURCE,
        repo="freriadoc/Avalon",
        rebuild_required=True,
        build_command=("cmake", "--build", "build", "--target", "llama-server"),
    ),
    ToolSpec("polystrata", "", ReleaseType.SOURCE, repo="simplexai-labs/PolyStrata", branch="main"),
    ToolSpec(
        "rustingstrata",
        project_cfg.exe_name("rustingstrata"),
        ReleaseType.RELEASE,
        repo="RustingStudio/RustingStrata",
        asset_pattern=_SPEC["rustingstrata_asset"],
        version_regex=r"(\d+\.\d+\.\d+)",
    ),
    *benchmark_tools(),
    ToolSpec(
        "shared/pstack", "", ReleaseType.SNAPSHOT, repo="cursor/plugins", source_path="pstack/skills", group="review"
    ),
    *pi_tools(),
    ToolSpec(
        "coding_agent/freehand", "", ReleaseType.SOURCE, repo="microsoft/FreeHand", branch="main", rebuild_required=True
    ),
    ToolSpec("coding_agent/oppi", "", ReleaseType.SNAPSHOT, repo="huggingface/oppi"),
    ToolSpec(
        "coding_agent/codex",
        project_cfg.exe_name("codex"),
        ReleaseType.RELEASE,
        repo="openai/codex",
        asset_pattern=_SPEC["codex_asset"],
        version_regex=r"(\d+\.\d+\.\d+(?:-alpha\.\d+(?:\.\d+)?)?)",
        version_prefix="rust-v",
    ),
    ToolSpec(
        "tools/codebase-memory-mcp",
        project_cfg.exe_name("codebase-memory-mcp"),
        ReleaseType.UV_TOOL,
        package="codebase-memory-mcp",
        python="3.14",
    ),
    ToolSpec(
        "tools/graphifyy",
        project_cfg.exe_name("graphify-mcp"),
        ReleaseType.UV_TOOL,
        package="graphifyy",
        extras=("mcp", "openai"),
    ),
    ToolSpec(
        "tools/open-webui", project_cfg.exe_name("open-webui"), ReleaseType.UV_TOOL, package="open-webui", python="3.11"
    ),
    ToolSpec(
        name=project_cfg.SDCPP_ROCM_DIR.relative_to(project_cfg.FRAMEWORKS_DIR).as_posix(),
        repo="leejet/stable-diffusion.cpp",
        exe=project_cfg.exe_name("sd-cli"),
        asset_pattern=_SPEC["sd_rocm"],
        release_type=ReleaseType.DATE,
    ),
    ToolSpec(
        name=project_cfg.SDCPP_VULKAN_DIR.relative_to(project_cfg.FRAMEWORKS_DIR).as_posix(),
        repo="leejet/stable-diffusion.cpp",
        exe=project_cfg.exe_name("sd-cli"),
        asset_pattern=_SPEC["sd_vulkan"],
        release_type=ReleaseType.DATE,
    ),
    ToolSpec(
        name="koboldcpp",
        repo="LostRuins/koboldcpp",
        exe=project_cfg.KOBOLDCPP_EXE.name,
        asset_pattern=_SPEC["kobold"],
        release_type=ReleaseType.RELEASE,
        version_regex=r"(\d+\.\d+(?:\.\d+)*)",
        version_prefix="v",
    ),
    ToolSpec(
        name=project_cfg.COMFYUI_ROCM_DIR.relative_to(project_cfg.FRAMEWORKS_DIR).as_posix(),
        exe="comfyui-rocm-updater.bat",
        release_type=ReleaseType.BAT,
        repo="patientx-cfz/comfyui-rocm",
        branch="master",
        tracked_checkouts="custom_nodes",
        in_use=_SPEC["comfyui_in_use"],
        deferred_reason=_SPEC["comfyui_deferred"],
    ),
]


def install_koboldcpp(
    asset: shared.Asset,
    destination: Path,
    temporary: Path,
    exe_name: str,
    *,
    download: Callable[[shared.Asset, Path], Path] | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    replace: Callable[[Path, Path], None] | None = None,
    frameworks_dir: Path | None = None,
    base_dir: Path | None = None,
) -> None:
    """Unpack KoboldCpp's single-file release once and replace the install with that tree.

    The launcher in the unpacked tree loads Python and its libraries from disk, so starts and
    version checks no longer extract the archive into a temporary folder.
    """
    root = project_cfg.FRAMEWORKS_DIR if frameworks_dir is None else frameworks_dir
    base = project_cfg.BASE_DIR if base_dir is None else base_dir
    destination = destination.resolve()
    destination.relative_to(root.resolve())
    release = (shared.download_asset if download is None else download)(asset, temporary)
    platform_api.make_executable(release)
    staged = shared.staging_directory(temporary, prefix=destination.name + "-")
    env = os.environ.copy()
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(temporary)
    result = (subprocess.run if runner is None else runner)(
        [str(release), "--unpack", str(staged)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=600,
        check=False,
    )
    if result.returncode or not (staged / exe_name).is_file() or not (staged / "koboldcpp.py").is_file():
        tail = (result.stderr or result.stdout or "").strip().splitlines()[-1:]
        raise shared.UpdateError(f"KoboldCpp unpack failed (exit {result.returncode}): {' '.join(tail) or staged}")
    platform_api.make_executable(staged / exe_name, 0o755)
    if replace is None:
        shared.replace_installation(staged, destination, frameworks_dir=root, base_dir=base)
    else:
        replace(staged, destination)


def install_codex(
    asset: shared.Asset,
    destination: Path,
    temporary: Path,
    exe_name: str,
    *,
    hooks: shared.UpdateHooks | None = None,
    frameworks_dir: Path | None = None,
    base_dir: Path | None = None,
) -> None:
    """Install the Codex CLI from its direct executable or archive asset."""
    downloaded = shared.download_asset(asset, temporary, hooks=hooks)
    staged = shared.staging_directory(temporary, prefix="codex-")
    output = staged / "install"
    output.mkdir()
    if any(downloaded.name.endswith(suffix) for suffix in (".zip", ".tar.gz", ".tar.bz2", ".tar.xz", ".tar")):
        unpacked = staged / "unpacked"
        unpacked.mkdir()
        shutil.unpack_archive(str(downloaded), str(unpacked))
        candidates = [
            path
            for path in unpacked.rglob("*")
            if path.is_file() and (same_executable_name(path, exe_name) or path.name.startswith("codex-"))
        ]
        if not candidates:
            raise shared.UpdateError(f"Downloaded release is missing {exe_name}")
        source = max(candidates, key=lambda path: path.stat().st_size)
        shutil.copy2(source, output / exe_name)
    else:
        shutil.copy(downloaded, output / exe_name)
    platform_api.make_executable(output / exe_name)
    if hooks is not None and hooks.replace is not None:
        hooks.replace(output, destination)
    elif frameworks_dir is None and base_dir is None:
        shared.replace_installation(output, destination)
    else:
        shared.replace_installation(output, destination, frameworks_dir=frameworks_dir, base_dir=base_dir)


def _uv_tool_versions(output: str) -> dict[str, str]:
    versions: dict[str, str] = {}
    for line in output.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and not parts[0].startswith("-") and parts[1].startswith("v"):
            versions[parts[0]] = parts[1][1:]
    return versions


def _pypi_release(package: str, get: Callable[..., Any]) -> tuple[str, str]:
    response = get(f"https://pypi.org/pypi/{package}/json", timeout=30)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise shared.UpdateError(f"{package}: PyPI returned a non-object response")
    info = payload.get("info")
    releases = payload.get("releases")
    latest = str(info.get("version") or "") if isinstance(info, dict) else ""
    if not latest:
        raise shared.UpdateError(f"{package}: PyPI response has no version")
    stamp = ""
    files = releases.get(latest) if isinstance(releases, dict) else None
    if isinstance(files, list):
        for item in files:
            if isinstance(item, dict):
                stamp = str(item.get("upload_time_iso_8601") or item.get("upload_time") or "")
                if stamp:
                    break
    return latest, stamp


def _uv_tool_update_command(tool: ToolSpec, uv: str, local: str | None) -> list[str]:
    package = tool.package
    if not package:
        raise shared.UpdateError(f"{tool.name}: missing package")
    spec = f"{package}[{','.join(tool.extras)}]" if tool.extras else package
    command = [uv, "tool", "upgrade", package] if local else [uv, "tool", "install", spec]
    cutoff = (datetime.now(UTC) - timedelta(days=tool.cooldown_days)).isoformat().replace("+00:00", "Z")
    command += ["--exclude-newer", cutoff]
    if tool.python:
        command += ["--python", tool.python]
    return command


def process_uv_tool(
    tool: ToolSpec,
    destination: Path,
    temporary: Path,
    check_only: bool,
    summary: shared.UpdateSummary | None,
    *,
    runner: Callable[..., Any] | None = None,
    get: Callable[..., Any] | None = None,
) -> None:
    """Check and update one uv tool from PyPI after its release cooldown."""
    del destination, temporary
    if not tool.package:
        raise shared.UpdateError(f"{tool.name}: missing package")
    uv = which_executable("uv") or "uv"
    run = subprocess.run if runner is None else runner
    fetch = requests.get if get is None else get
    listed = run([uv, "tool", "list"], capture_output=True, text=True, check=False, timeout=60)
    local = _uv_tool_versions(str(listed.stdout or "")).get(tool.package)
    latest, stamp = _pypi_release(tool.package, fetch)
    print(render_fields((("Local version", local or "NOT INSTALLED"), ("Latest version", latest))))
    if local and local == latest:
        print("[INFO] Status: UP TO DATE")
        if summary is not None:
            summary.record(tool, "current")
        return
    if shared.release_too_young(tool, stamp):
        if summary is not None:
            summary.record(tool, "current")
        return
    print("[INFO] Status: UPDATE AVAILABLE")
    if summary is not None:
        summary.record(tool, "available")
    if check_only:
        return
    command = _uv_tool_update_command(tool, uv, local)
    print(f"[INFO] Status: UPDATING {tool.package}")
    result = run(command, capture_output=True, text=True, check=False, timeout=600)
    output = f"{result.stdout or ''}{result.stderr or ''}".strip()
    if output:
        print("\n".join(output.splitlines()[-8:]))
    if result.returncode:
        raise shared.UpdateError(f"{tool.name}: uv tool update exited {result.returncode}")
    print(f"[INFO] Status: UPDATED {tool.package} -> {latest}")


def process_js_package(
    tool: cfg.ToolSpec, dest_dir: Path, check_only: bool, *, hooks: shared.UpdateHooks | None = None
) -> bool:
    if tool.package is None:
        raise shared.UpdateError(f"Missing npm package for {tool.name}")
    get = requests.get if hooks is None or hooks.http_get is None else hooks.http_get
    response = get(f"https://registry.npmjs.org/{tool.package}/latest", timeout=30)
    response.raise_for_status()
    latest_payload = response.json()
    if not isinstance(latest_payload, dict):
        raise shared.UpdateError(f"{tool.name}: npm registry returned a non-object response")
    latest = str(latest_payload["version"])
    manifest = dest_dir / "node_modules" / tool.package / "package.json"
    if manifest.exists():
        local_payload = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(local_payload, dict):
            raise shared.UpdateError(f"{tool.name}: installed package.json is not a JSON object")
        local = str(local_payload["version"])
    else:
        local = None
    print(render_fields((("Local version", local or "NOT INSTALLED"), ("Latest version", latest))))
    if local == latest:
        print("[INFO] Status: UP TO DATE")
        return False
    registry = get(f"https://registry.npmjs.org/{tool.package}", timeout=30)
    registry.raise_for_status()
    registry_payload = registry.json()
    times = registry_payload.get("time") or {} if isinstance(registry_payload, dict) else {}
    if shared.release_too_young(tool, str(times.get(latest, ""))):
        return False
    print("[INFO] Status: UPDATE AVAILABLE")
    if not check_only:
        print(f"[INFO] Status: UPDATING {tool.package} ({local or 'NOT INSTALLED'} -> {latest})")
        installer = install_exact if hooks is None or hooks.install_package is None else hooks.install_package
        installer(dest_dir, f"{tool.package}@{latest}")
        print(f"[INFO] Status: UPDATED {tool.package} -> {latest}")
    return True


def installed_desktop_version(tool: ToolSpec, dest_dir: Path, *, hooks: shared.UpdateHooks | None = None) -> str | None:
    """Packaged builds keep package.json inside app.asar, so read the version the.

    executable carries instead of
    launching the app.
    """
    if tool.version_file:
        version_path = dest_dir / tool.version_file
        return version_path.read_text(encoding="utf-8").strip() or None if version_path.is_file() else None
    manifest = dest_dir / "resources" / "app" / "package.json"
    if manifest.is_file():
        payload = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise shared.UpdateError(f"{tool.name}: packaged package.json is not a JSON object")
        version = payload.get("version")
        return str(version) if version is not None else None
    exe = dest_dir / tool.exe
    if not exe.is_file():
        return None
    command = platform_api.executable_version_command(exe)
    if command is None:
        return None
    result = shared.command_runner(hooks)(command, capture_output=True, text=True, check=False)
    return result.stdout.strip() or None


def feed_details(tool: ToolSpec, *, hooks: shared.UpdateHooks | None = None) -> tuple[str, str, str, int | None, str]:
    """Version, installer URL, sha512 (base64), size and releaseDate from an electron-builder feed."""
    get = requests.get if hooks is None or hooks.http_get is None else hooks.http_get
    response = get(f"{tool.feed.rstrip('/')}/{tool.channel}.yml", timeout=30)
    response.raise_for_status()
    data = yaml.safe_load(response.text) or {}
    files = data.get("files") or [{}]
    version = str(data.get("version") or "").strip()
    url = str(data.get("path") or files[0].get("url") or "").strip()
    digest = str(data.get("sha512") or files[0].get("sha512") or "").strip()
    size = files[0].get("size") or data.get("size")
    if not version or not url or not digest:
        raise shared.UpdateError(f"{tool.name}: incomplete update feed")
    return version, url, digest, int(size) if size else None, str(data.get("releaseDate") or "")


def app_running(dest_dir: Path) -> bool:
    """True while a process runs from inside the installation folder."""

    prefix = os.path.normcase(os.path.abspath(dest_dir)).rstrip("\\") + "\\"
    for process in psutil.process_iter(["exe"]):
        exe = process.info.get("exe")
        if exe and os.path.normcase(exe).startswith(prefix):
            return True
    return False


def stop_app(dest_dir: Path) -> None:
    """An installer covers its files: a running app is ended, not waited for."""

    prefix = os.path.normcase(os.path.abspath(dest_dir)).rstrip("\\") + "\\"
    for process in psutil.process_iter(["exe"]):
        exe = process.info.get("exe")
        if exe and os.path.normcase(exe).startswith(prefix):
            print(f"[INFO] Status: STOPPING {process.pid}")
            try:
                process.kill()
                process.wait(timeout=15)
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.TimeoutExpired):
                continue


def download_feed_installer(
    tool: ToolSpec, details: tuple[str, str, str, int | None, str], *, hooks: shared.UpdateHooks | None = None
) -> Path:
    _version, url, digest, size, _release_date = details
    folder = project_cfg.component("shared").cache_dir / "desktop"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / url.rstrip("/").rsplit("/", 1)[-1]
    hasher = hashlib.sha512()
    written = 0
    get = requests.get if hooks is None or hooks.http_get is None else hooks.http_get
    with get(url, stream=True, timeout=60) as response:
        response.raise_for_status()
        with target.open("wb") as output:
            for chunk in response.iter_content(chunk_size=1 << 20):
                output.write(chunk)
                hasher.update(chunk)
                written += len(chunk)
    if size is not None and written != size:
        raise shared.UpdateError(f"{tool.name}: installer size {written} does not match the feed")
    if base64.b64encode(hasher.digest()).decode() != digest:
        raise shared.UpdateError(f"{tool.name}: installer sha512 does not match the feed")
    return target


def install_lemonade(
    asset: shared.Asset,
    destination: Path,
    temporary: Path,
    exe_name: str,
    *,
    download: Callable[[shared.Asset, Path], Path] | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    replace: Callable[[Path, Path], None] | None = None,
    frameworks_dir: Path | None = None,
    base_dir: Path | None = None,
) -> None:
    """Extract Lemonade's MSI into the component folder, keeping the installed app and server layout."""
    root = project_cfg.FRAMEWORKS_DIR if frameworks_dir is None else frameworks_dir
    base = project_cfg.BASE_DIR if base_dir is None else base_dir
    destination = destination.resolve()
    destination.relative_to(root.resolve())
    msi = (shared.download_asset if download is None else download)(asset, temporary)
    extracted = shared.staging_directory(temporary, prefix="lemonade-msi-")
    result = (subprocess.run if runner is None else runner)(
        ["msiexec", "/a", str(msi.resolve()), "/qn", f"TARGETDIR={extracted.resolve()}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
        check=False,
    )
    server = project_cfg.exe_name("LemonadeServer")
    candidates = [
        path
        for path in extracted.rglob("lemonade_server")
        if path.is_dir() and (path / exe_name).is_file() and (path / "bin" / server).is_file()
    ]
    if result.returncode or not candidates:
        tail = (result.stderr or result.stdout or "").strip().splitlines()[-1:]
        raise shared.UpdateError(
            f"Lemonade MSI extract failed (exit {result.returncode}): {' '.join(tail) or extracted}"
        )
    if replace is None:
        shared.replace_installation(candidates[0], destination, frameworks_dir=root, base_dir=base)
    else:
        replace(candidates[0], destination)


def install_desktop(tool: ToolSpec, dest_dir: Path, version: str, *, hooks: shared.UpdateHooks | None = None) -> None:
    """Install a newer desktop app silently, then confirm the version it reports."""
    if tool.feed:
        fetch = (
            download_feed_installer if hooks is None or hooks.download_installer is None else hooks.download_installer
        )
        installer = fetch(tool, feed_details(tool, hooks=hooks))
    else:
        _release, asset = shared.get_release(tool, hooks=hooks)
        installer = shared.download_asset(asset, project_cfg.component("shared").cache_dir / "desktop", hooks=hooks)
    print(f"[INFO] Status: INSTALLING {version}")
    arguments = tool.installer_args or ("/S", "/D={dest}")
    command = [str(installer), *(argument.format(dest=dest_dir) for argument in arguments)]
    shared.command_runner(hooks)(command, check=True, timeout=1800)
    installed_fn = (
        installed_desktop_version if hooks is None or hooks.installed_version is None else hooks.installed_version
    )
    installed = installed_fn(tool, dest_dir)
    if installed != version:
        raise shared.UpdateError(f"{tool.name}: installer left {installed} installed, expected {version}")
    print(f"[INFO] Status: UPDATED to {installed}")
    installer.unlink(missing_ok=True)


def process_desktop(
    tool: ToolSpec,
    dest_dir: Path,
    check_only: bool,
    summary: shared.UpdateSummary | None,
    *,
    hooks: shared.UpdateHooks | None = None,
) -> None:
    """Compare the installed Electron app with its feed and install it when it is closed.

    An update run covers the host: the app is stopped so the installer can replace it.
    """
    installed_fn = (
        installed_desktop_version if hooks is None or hooks.installed_version is None else hooks.installed_version
    )
    local = installed_fn(tool, dest_dir)
    if tool.feed:
        details = feed_details(tool, hooks=hooks)
        latest, published_at = details[0], details[4]
    else:
        release = shared.json_fetcher(hooks)(f"{shared.github.API}/repos/{tool.repo}/releases/latest")
        latest = str(release.get("tag_name", "")).lstrip("v")
        published_at = str(release.get("published_at", ""))
    print(render_fields((("Local version", local or "NOT INSTALLED"), ("Latest version", latest or "UNKNOWN"))))
    if local and latest and local == latest:
        print("[INFO] Status: UP TO DATE")
        if summary is not None:
            summary.record(tool, "current")
        return
    if shared.release_too_young(tool, published_at):
        if summary is not None:
            summary.record(tool, "current")
        return
    running = app_running if hooks is None or hooks.app_running is None else hooks.app_running
    if running(dest_dir):
        stopper = stop_app if hooks is None or hooks.stop_application is None else hooks.stop_application
        stopper(dest_dir)
    print("[INFO] Status: UPDATE AVAILABLE")
    if summary is not None:
        summary.record(tool, "available")
    if not check_only and latest:
        install_desktop(tool, dest_dir, latest, hooks=hooks)


def process_tool(
    tool: ToolSpec,
    destination: Path,
    temporary: Path,
    check_only: bool,
    summary: shared.UpdateSummary | None,
    *,
    hooks: shared.UpdateHooks | None = None,
) -> None:
    if tool.release_type == ReleaseType.NPM:
        needed = process_js_package(tool, destination, check_only, hooks=hooks)
        if summary is not None:
            summary.record(tool, "available" if needed else "current")
    elif tool.release_type == ReleaseType.BAT:
        process_bat(tool, destination, destination / tool.exe, check_only, summary, hooks=hooks)
    elif tool.release_type == ReleaseType.DESKTOP:
        process_desktop(tool, destination, check_only, summary, hooks=hooks)
