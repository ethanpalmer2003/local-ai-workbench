"""Other framework catalog and delegated/package update handlers."""

import ast
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import psutil
import requests
import yaml

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent.pi import packages as pi_packages
from scripts.download.frameworks import update_shared as shared
from scripts.download.frameworks import update_types as cfg
from scripts.download.frameworks.js_installs import install_exact
from scripts.download.frameworks.update_types import ReleaseType, ToolSpec
from scripts.shared.platform import api as platform_api
from scripts.shared.tables import render_fields, render_table

__all__ = [
    "app_running",
    "benchmark_tools",
    "checkout_drift",
    "download_feed_installer",
    "feed_details",
    "install_desktop",
    "install_koboldcpp",
    "installed_desktop_version",
    "managed_nodes",
    "modify_specspeed",
    "pi_tools",
    "process_bat",
    "process_desktop",
    "process_js_package",
    "process_tool",
    "pull_checkout",
    "restrict_specspeed",
    "stop_app",
]

_SPEC = platform_api.target_module("scripts.download.frameworks", "download_specs").OTHER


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
            "benchmarks/specspeed",
            "specspeed.py",
            ReleaseType.SNAPSHOT,
            repo="aipruner/qwen3.8-3bit-test-in-16GB-GPU",
            source_path="harness/specspeed.py",
            group="benchmarks",
        ),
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
        "avalon",
        "build/bin/" + project_cfg.exe_name("llama-server"),
        ReleaseType.SOURCE,
        repo="freriadoc/Avalon",
        rebuild_required=True,
        rebase_local=True,
        build_command=("cmake", "--build", "build", "--target", "llama-server"),
    ),
    *benchmark_tools(),
    *pi_tools(),
    ToolSpec("coding_agent/littlecoder", "", ReleaseType.NPM, package="little-coder", in_use=False),
    ToolSpec("coding_agent/nanocoder", "", ReleaseType.NPM, package="@nanocollective/nanocoder", in_use=False),
    ToolSpec(
        "coding_agent/ohmypi",
        _SPEC["omp_exe"],
        ReleaseType.RELEASE,
        repo="can1357/oh-my-pi",
        asset_pattern=_SPEC["omp_asset"],
        version_regex=r"(\d+\.\d+\.\d+)",
        version_prefix="v",
        in_use=False,
    ),
    ToolSpec(
        "coding_agent/deepseek",
        "DeepSeek Harness.exe",
        ReleaseType.DESKTOP,
        feed=_SPEC["deepseek_feed"],
        channel="nightly",
        in_use=False,
        deferred_reason=_SPEC["deepseek_deferred"],
    ),
    ToolSpec(
        name="coding_agent/gaiacpp",
        exe=project_cfg.exe_name("gaiacpp"),
        release_type=ReleaseType.DATE,
        repo="amd/gaia",
        asset_pattern=_SPEC["gaiacpp"],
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
    print("[INFO] Status: UPDATE AVAILABLE")
    if not check_only:
        print(f"[INFO] Status: UPDATING {tool.package} ({local or 'NOT INSTALLED'} -> {latest})")
        installer = install_exact if hooks is None or hooks.install_package is None else hooks.install_package
        installer(dest_dir, f"{tool.package}@{latest}")
        print(f"[INFO] Status: UPDATED {tool.package} -> {latest}")
    return True


GITHUB_REMOTE = re.compile(r"github\.com[/:]([^/\s]+)/([^/\s]+?)(?:\.git)?\s*$", re.MULTILINE)
UPDATER_NODE = re.compile(r'call\s+:UpdateCustomNode\s+"([^"]+)"\s+"(https://github\.com/[^"]+)"', re.IGNORECASE)


def managed_nodes(script: Path) -> list[tuple[str, str]]:
    """Custom nodes the vendor updater itself pulls, read from its own script."""
    if not script.is_file():
        return []
    return UPDATER_NODE.findall(script.read_text(encoding="utf-8", errors="replace"))


def _checkout_drift(
    checkout: Path, managed: set[str], *, hooks: shared.UpdateHooks | None = None
) -> tuple[str, str, str, bool] | None:
    config = checkout / ".git" / "config"
    if not config.is_file():
        return None
    remote = GITHUB_REMOTE.search(config.read_text(encoding="utf-8", errors="replace"))
    if remote is None:
        return None
    command = ["git", "-c", f"safe.directory={checkout.as_posix()}", "-C", str(checkout)]
    run = shared.command_runner(hooks)
    branch = run(
        [*command, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, check=False
    ).stdout.strip()
    local = run([*command, "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    if not branch or not local.stdout.strip():
        return None
    latest = shared.json_fetcher(hooks)(
        f"{shared.github.API}/repos/{remote.group(1)}/{remote.group(2)}/commits/{branch}"
    )
    if local.stdout.strip() != latest["sha"]:
        return (checkout.name, local.stdout.strip()[:7], latest["sha"][:7], checkout.name in managed)
    return None


def checkout_drift(
    folder: Path, managed: set[str], *, hooks: shared.UpdateHooks | None = None
) -> list[tuple[str, str, str, bool]]:
    """Checkouts whose HEAD is behind their GitHub origin. The flag marks vendor-managed ones.

    Each checkout costs one git read and one API call, so a few run at once. The result keeps the
    sorted folder order so the report does not depend on which reply arrived first.
    """
    if not folder.is_dir():
        return []
    checkouts = [path for path in sorted(folder.iterdir()) if (path / ".git" / "config").is_file()]
    if not checkouts:
        return []
    with ThreadPoolExecutor(max_workers=min(4, len(checkouts))) as pool:
        return [
            row
            for row in pool.map(lambda path: _checkout_drift(path, managed, hooks=hooks), checkouts)
            if row is not None
        ]


def pull_checkout(checkout: Path, *, hooks: shared.UpdateHooks | None = None) -> str:
    """Fast-forward a single checkout. Raises when upstream and local have diverged."""
    command = ["git", "-c", f"safe.directory={checkout.as_posix()}", "-C", str(checkout)]
    run = shared.command_runner(hooks)
    branch = run(
        [*command, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, check=False
    ).stdout.strip()
    run([*command, "pull", "--ff-only", "origin", branch], check=True, timeout=180)
    return run([*command, "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True, check=False).stdout.strip()


def _report_drift(drift: list[tuple[str, str, str, bool]]) -> None:
    if drift:
        print(
            render_table(
                [
                    [name, local_sha, remote_sha, "vendor updater" if via_vendor else "updater pull"]
                    for name, local_sha, remote_sha, via_vendor in drift
                ],
                ("name", "local", "remote", "via"),
            )
        )


def _pull_drift(
    folder: Path, drift: list[tuple[str, str, str, bool]], *, hooks: shared.UpdateHooks | None = None
) -> None:
    for name, _local_sha, _remote_sha, via_vendor in drift:
        if not via_vendor:
            print(f"[INFO] Status: PULLING {name}")
            pull_checkout(folder / name, hooks=hooks)


UPDATER_COMPLETE = "Update complete!"
UPDATER_SELF_DELETE = "The batch file cannot be found."


def _self_deleted_after_completion(code: int, output: str) -> bool:
    """The vendor script deletes itself under the relaunch name, so cmd exits 1 after completion."""
    return code == 1 and UPDATER_COMPLETE in output and UPDATER_SELF_DELETE in output


def _run_updater(exe: Path, dest_dir: Path, *, hooks: shared.UpdateHooks | None = None) -> int:
    """Run the vendor updater attached, under the name that suppresses its self-relaunch."""
    environment = os.environ.copy()
    environment["PIP_REQUIRE_VIRTUALENV"] = "false"
    guard = exe if exe.name == RELAUNCH_NAME else dest_dir / RELAUNCH_NAME
    if guard != exe:
        shutil.copyfile(exe, guard)
    print("[INFO] Status: UPDATING IN THIS RUN; vendor output goes to the log")
    try:
        completed = shared.command_runner(hooks)(
            [*platform_api.batch_shell_prefix(), str(guard)],
            cwd=dest_dir,
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            **platform_api.hidden_process_options(),
        )
        output = f"{completed.stdout or ''}{completed.stderr or ''}"
        code = completed.returncode
        if _self_deleted_after_completion(code, output):
            code = 0
        elif code and output.strip():
            print("\n".join(output.splitlines()[-20:]))
    finally:
        guard.unlink(missing_ok=True)
    return code


RELAUNCH_NAME = "_updater_relaunch.bat"


def _vendor_batch_state(
    tool: ToolSpec,
    dest_dir: Path,
    exe: Path,
    check_only: bool,
    summary: shared.UpdateSummary | None,
    *,
    hooks: shared.UpdateHooks | None = None,
) -> bool:
    """None-safe report of a vendor-managed checkout: True when the call is finished."""
    if not tool.repo:
        print("[INFO] Status: APP UPDATE REQUIRED (no version feed; the app's own updater owns it)")
        if summary is not None:
            summary.record(tool, "app_update", "external updater; version check unavailable", actionable=True)
        return True
    command = ["git", "-c", f"safe.directory={dest_dir.as_posix()}", "-C", str(dest_dir)]
    run = shared.command_runner(hooks)
    local = run([*command, "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    latest = shared.json_fetcher(hooks)(f"{shared.github.API}/repos/{tool.repo}/commits/{tool.branch}")["sha"]
    print(render_fields((("Local commit", local.stdout.strip() or "NOT INSTALLED"), ("Upstream commit", latest))))
    folder = dest_dir / tool.tracked_checkouts
    drift_fn = checkout_drift if hooks is None or hooks.checkout_drift is None else hooks.checkout_drift
    drift = drift_fn(folder, {name for name, _url in managed_nodes(exe)}, hooks=hooks) if tool.tracked_checkouts else []
    _report_drift(drift)
    core_stale = local.stdout.strip() != latest
    if not core_stale and not drift:
        print("[INFO] Status: UP TO DATE")
        if summary is not None:
            summary.record(tool, "current")
        return True
    print("[INFO] Status: UPDATE AVAILABLE")
    if summary is not None:
        summary.record(tool, "available", f"{len(drift)} custom node(s) behind" if drift else "")
    if check_only:
        return True
    _pull_drift(folder, drift, hooks=hooks)
    if not core_stale and not any(entry[3] for entry in drift):
        print("[INFO] Status: UPDATED")
        return True
    return False


def process_bat(
    tool: ToolSpec,
    dest_dir: Path,
    exe: Path,
    check_only: bool,
    summary: shared.UpdateSummary | None,
    *,
    hooks: shared.UpdateHooks | None = None,
) -> None:
    """Compare the checkout's commit when the entry names its repo, then run its updater.

    the check recorded an available update. Its
    outcome replaces that line
    """
    if _vendor_batch_state(tool, dest_dir, exe, check_only, summary, hooks=hooks):
        return
    if not exe.exists():
        raise shared.UpdateError(f"Updater not found: {exe}")
    code = _run_updater(exe, dest_dir, hooks=hooks)
    if summary is not None:
        summary.discard(tool)
        if code == 0:
            summary.record(tool, "current", "updater finished")
        else:
            summary.record(tool, "failures", f"updater exited {code}")
    print("Status: UPDATED" if code == 0 else f"Status: UPDATE FAILED (updater exited {code})")


def installed_desktop_version(tool: ToolSpec, dest_dir: Path, *, hooks: shared.UpdateHooks | None = None) -> str | None:
    """Packaged builds keep package.json inside app.asar, so read the version the.

    executable carries instead of
    launching the app.
    """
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


def feed_details(tool: ToolSpec, *, hooks: shared.UpdateHooks | None = None) -> tuple[str, str, str, int | None]:
    """Version, installer URL, sha512 (base64) and size from an electron-builder feed."""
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
    return version, url, digest, int(size) if size else None


def app_running(dest_dir: Path) -> bool:
    """True while a process runs from inside the installation folder."""

    prefix = os.path.normcase(os.path.abspath(dest_dir)).rstrip("\\") + "\\"
    for process in psutil.process_iter(["exe"]):
        exe = process.info.get("exe")
        if exe and os.path.normcase(exe).startswith(prefix):
            return True
    return False


def stop_app(dest_dir: Path) -> None:
    """An installer owns its files: a running app is ended, not waited for."""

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
    tool: ToolSpec, details: tuple[str, str, str, int | None], *, hooks: shared.UpdateHooks | None = None
) -> Path:
    _version, url, digest, size = details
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
    shared.command_runner(hooks)([str(installer), "/S", f"/D={dest_dir}"], check=True, timeout=1800)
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

    An update run owns the host: the app is stopped so the installer can replace it.
    """
    installed_fn = (
        installed_desktop_version if hooks is None or hooks.installed_version is None else hooks.installed_version
    )
    local = installed_fn(tool, dest_dir)
    if tool.feed:
        latest = feed_details(tool, hooks=hooks)[0]
    else:
        release = shared.json_fetcher(hooks)(f"{shared.github.API}/repos/{tool.repo}/releases/latest")
        latest = str(release.get("tag_name", "")).lstrip("v")
    print(render_fields((("Local version", local or "NOT INSTALLED"), ("Latest version", latest or "UNKNOWN"))))
    if local and latest and local == latest:
        print("[INFO] Status: UP TO DATE")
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


def _prompt_label(entry: ast.expr) -> str:
    """The scope label a specspeed prompt carries: a bare string, or the first item of a tuple."""
    try:
        value = ast.literal_eval(entry)
    except (ValueError, SyntaxError) as error:
        raise shared.UpdateError(f"specspeed prompt is not a literal: {ast.unparse(entry)}") from error
    if isinstance(value, str):
        return value
    if isinstance(value, (tuple, list)) and value and isinstance(value[0], str):
        return value[0]
    raise shared.UpdateError(f"specspeed prompt names no scope: {ast.unparse(entry)}")


def restrict_specspeed(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    node = next(
        (
            node
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "PROMPTS" for target in node.targets)
        ),
        None,
    )
    if node is None:
        raise shared.UpdateError(f"specspeed has no PROMPTS assignment: {path}")
    if not isinstance(node.value, ast.List):
        raise shared.UpdateError(f"specspeed PROMPTS is not a list literal: {path}")
    prompts = [entry for entry in node.value.elts if _prompt_label(entry) in ("code", "code2", "prose_en")]
    lines = source.splitlines(keepends=True)
    lines[node.lineno - 1 : node.end_lineno] = [
        "PROMPTS = " + ast.unparse(ast.List(elts=prompts, ctx=ast.Load())) + "\n"
    ]
    path.write_text("".join(lines), encoding="utf-8")


def modify_specspeed(directory: Path) -> list[str]:
    restrict_specspeed(directory / "specspeed.py")
    return ["Retained only code, code2, prose_en prompts; English/code only."]
