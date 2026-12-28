"""Other framework catalog and delegated/package update handlers."""

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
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
from scripts.tools.maintenance.state_cleanup import clear_read_only

__all__ = [
    "app_running",
    "benchmark_tools",
    "checkout_drift",
    "download_feed_installer",
    "feed_details",
    "install_codex",
    "install_desktop",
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
        "coding_agent/goose",
        project_cfg.exe_name("goose"),
        ReleaseType.RELEASE,
        repo="aaif-goose/goose",
        asset_pattern=_SPEC["goose_asset"],
        version_regex=r"(\d+\.\d+\.\d+)",
        version_prefix="v",
        in_use=False,
    ),
    ToolSpec(
        "coding_agent/freehand", "", ReleaseType.SOURCE, repo="microsoft/FreeHand", branch="main", rebuild_required=True
    ),
    ToolSpec("coding_agent/paseo", "", ReleaseType.NPM, package="@getpaseo/cli", in_use=False),
    ToolSpec("coding_agent/oppi", "", ReleaseType.SNAPSHOT, repo="huggingface/oppi"),
    ToolSpec(
        "coding_agent/opencode",
        project_cfg.exe_name("opencode-desktop"),
        ReleaseType.DESKTOP,
        repo="anomalyco/opencode",
        asset_pattern=_SPEC["opencode_asset"],
        version_file="opencode-cli.version",
        installer_args=("--silent", "--dir", "{dest}"),
        in_use=_SPEC["opencode_in_use"],
        deferred_reason=_SPEC["opencode_deferred"],
    ),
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
        cooldown_days=14,
        in_use=False,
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
            if path.is_file() and (path.name == exe_name or path.name.startswith("codex-"))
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
    uv = shutil.which("uv") or "uv"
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


def _checkout_repo(checkout: Path) -> str | None:
    """The owner/name a checkout's origin points at, from its git config."""
    config = checkout / ".git" / "config"
    if not config.is_file():
        return None
    match = GITHUB_REMOTE.search(config.read_text(encoding="utf-8", errors="replace"))
    return f"{match.group(1)}/{match.group(2)}" if match else None


def pull_checkout(checkout: Path, *, hooks: shared.UpdateHooks | None = None, cooldown_days: int = 3) -> str:
    """Fast-forward a checkout, then settle on its aged commit. Raises when upstream and local have diverged."""
    command = ["git", "-c", f"safe.directory={checkout.as_posix()}", "-C", str(checkout)]
    run = shared.command_runner(hooks)
    branch = run(
        [*command, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, check=False
    ).stdout.strip()
    if not branch or branch == "HEAD":
        resolved = run(
            [*command, "rev-parse", "--abbrev-ref", "origin/HEAD"], capture_output=True, text=True, check=False
        ).stdout.strip()
        branch = resolved.removeprefix("origin/")
    repo = _checkout_repo(checkout)
    if not repo or not branch:
        raise shared.UpdateError(f"{checkout.name}: no GitHub origin branch to apply the release cooldown to")
    tool = ToolSpec(checkout.name, "", ReleaseType.SOURCE, repo=repo, branch=branch, cooldown_days=cooldown_days)
    aged = shared.aged_commit(tool, shared.branch_commits(tool, hooks=hooks))
    if aged is None:
        print(f"[INFO] {checkout.name}: no commit at least {cooldown_days}d old on {branch}; deferred")
    else:
        local = run([*command, "rev-parse", "HEAD"], capture_output=True, text=True, check=False).stdout.strip()
        if local != aged:
            contains = run([*command, "merge-base", "--is-ancestor", aged, "HEAD"], capture_output=True, check=False)
            if contains.returncode != 0:
                run([*command, "pull", "--ff-only", "origin", branch], check=True, timeout=180)
                run([*command, "checkout", "--quiet", aged], check=True, timeout=180)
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
    folder: Path,
    drift: list[tuple[str, str, str, bool]],
    *,
    hooks: shared.UpdateHooks | None = None,
    cooldown_days: int = 3,
) -> None:
    for name, _local_sha, _remote_sha, via_vendor in drift:
        if not via_vendor:
            print(f"[INFO] Status: PULLING {name}")
            pull_checkout(folder / name, hooks=hooks, cooldown_days=cooldown_days)


UPDATER_COMPLETE = "Update complete!"
UPDATER_SELF_DELETE = "The batch file cannot be found."


def _self_deleted_after_completion(code: int, output: str) -> bool:
    """The vendor script deletes itself under the relaunch name, so cmd exits 1 after completion."""
    return code == 1 and UPDATER_COMPLETE in output and UPDATER_SELF_DELETE in output


def _patch_updater(text: str, mirror_url: str) -> str:
    """Retarget a vendor updater copy at the aged mirror and mute its custom-node and wheel steps.

    The vendor's custom-node pulls and its latest-release wheel would otherwise undo the cooldown inside its own run.
    A missing pattern fails loud instead of running the script ungated.
    """
    patched, count = re.subn(r'(?m)^set "REPO_URL=.*$', lambda _m: f'set "REPO_URL={mirror_url}"', text)
    if not count:
        raise shared.UpdateError("vendor updater carries no REPO_URL line to retarget at the aged mirror")
    patched, nodes = re.subn(r"(?m)^(call :UpdateCustomNode .*)$", r"rem \1", patched)
    if not nodes:
        raise shared.UpdateError("vendor updater carries no custom-node calls to gate")
    patched, sage = re.subn(r"(?m)^(call :UpdateSageAttention.*)$", r"rem \1", patched)
    if not sage:
        raise shared.UpdateError("vendor updater carries no sageattention call to gate")
    return patched


def _run_updater(
    exe: Path,
    dest_dir: Path,
    *,
    hooks: shared.UpdateHooks | None = None,
    mirror_url: str | None = None,
    constraints: Path | None = None,
) -> int:
    """Run the vendor updater attached, under the name that suppresses its self-relaunch."""
    environment = os.environ.copy()
    environment["PIP_REQUIRE_VIRTUALENV"] = "false"
    if constraints is not None:
        environment["PIP_CONSTRAINT"] = str(constraints)
    guard = exe if exe.name == RELAUNCH_NAME else dest_dir / RELAUNCH_NAME
    if guard != exe:
        if mirror_url:
            guard.write_text(
                _patch_updater(exe.read_text(encoding="utf-8", errors="replace"), mirror_url), encoding="utf-8"
            )
        else:
            shutil.copyfile(exe, guard)
    elif mirror_url:
        raise shared.UpdateError("cannot retarget the installed updater in place; the guard copy is the script itself")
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
MIRROR_NAME = "_cooldown_mirror"
TORCH_LINE = re.compile(r"^\s*(torch|torchvision|torchaudio)\s*([=<>!~]|$)", re.IGNORECASE)


class _AgedPipUnavailableError(Exception):
    """No aged resolution exists for the vendor requirements. the whole update defers."""


def _prepare_pip_constraints(
    mirror: Path, dest_dir: Path, cooldown_days: int, *, hooks: shared.UpdateHooks | None = None
) -> tuple[Path, Path]:
    """Compile the aged tree's requirements to aged pins, to constrain the vendor pip step with.

    uv resolves the full closure excluding anything uploaded inside the window, so transitive packages age too. Any
    failure defers the whole update: a partial install would mix aged code with fresh packages.
    """
    requirements = mirror / "requirements.txt"
    if not requirements.is_file():
        raise _AgedPipUnavailableError("the aged tree carries no requirements.txt")
    lines = [
        line
        for line in (raw.strip() for raw in requirements.read_text(encoding="utf-8").splitlines())
        if line and not line.startswith("#") and not TORCH_LINE.match(line)
    ]
    filtered = dest_dir / "_cooldown_requirements.txt"
    filtered.write_text("\n".join(lines) + "\n", encoding="utf-8")
    venv_cfg = dest_dir / "python_env" / "pyvenv.cfg"
    found = re.search(
        r"(?m)^version\s*=\s*(\d+\.\d+(?:\.\d+)?)",
        venv_cfg.read_text(encoding="utf-8").strip() if venv_cfg.is_file() else "",
    )
    uv = shutil.which("uv")
    if not found or not uv:
        raise _AgedPipUnavailableError("cannot read the venv python version or find uv to age-resolve requirements")
    constraints = dest_dir / "_cooldown_constraints.txt"
    cutoff = (datetime.now(UTC) - timedelta(days=cooldown_days)).isoformat().replace("+00:00", "Z")
    result = shared.command_runner(hooks)(
        [
            uv,
            "pip",
            "compile",
            str(filtered),
            "--exclude-newer",
            cutoff,
            "--python-version",
            found.group(1),
            "-o",
            str(constraints),
            "--no-header",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode or not constraints.is_file():
        detail = (result.stderr or "").strip().splitlines()
        raise _AgedPipUnavailableError(detail[-1] if detail else "uv pip compile failed")
    return constraints, filtered


SAGE_WHEELS = (
    ("gfx1201", "thehybrid1337/sageattention-rocm-gfx1201-win", "sageattention-2.2.0-cp312-cp312-win_amd64.whl"),
    ("", "patientx/sageattention-autotune", "sageattention-2.2.0-py3-none-any.whl"),
)


def _prepare_mirror(
    tool: ToolSpec, dest_dir: Path, aged: str, head: str, *, hooks: shared.UpdateHooks | None = None
) -> Path:
    """A shallow local clone parked on the aged commit, served to the vendor script as its remote."""
    mirror = dest_dir / MIRROR_NAME
    if mirror.exists():
        shutil.rmtree(mirror, onexc=clear_read_only)
    run = shared.command_runner(hooks)
    run(
        [
            "git",
            "clone",
            "--quiet",
            "--depth",
            "1",
            "--branch",
            tool.branch,
            f"https://github.com/{tool.repo}.git",
            str(mirror),
        ],
        check=True,
    )
    if aged != head:
        command = ["git", "-c", f"safe.directory={mirror.as_posix()}", "-C", str(mirror)]
        run([*command, "fetch", "--quiet", "--depth", "1", "origin", aged], check=True)
        run([*command, "checkout", "--quiet", aged], check=True)
    return mirror


def _install_vendor_node(
    name: str, url: str, folder: Path, *, hooks: shared.UpdateHooks | None = None, cooldown_days: int = 3
) -> None:
    """Clone a missing vendor-managed node and land it on its aged commit."""
    match = GITHUB_REMOTE.search(url)
    if not match:
        print(f"[INFO] Status: SKIPPING {name}; not a GitHub URL")
        return
    repo = f"{match.group(1)}/{match.group(2)}"
    info = shared.json_fetcher(hooks)(f"{shared.github.API}/repos/{repo}")
    branch = str(info.get("default_branch") or "main") if isinstance(info, dict) else "main"
    tool = ToolSpec(name, "", ReleaseType.SOURCE, repo=repo, branch=branch, cooldown_days=cooldown_days)
    aged = shared.aged_commit(tool, shared.branch_commits(tool, hooks=hooks))
    dest = folder / name
    result = shared.command_runner(hooks)(["git", "clone", "--quiet", url, str(dest)], capture_output=True, check=False)
    if result.returncode:
        print(f"[INFO] Status: FAILED TO CLONE {name}")
        return
    if aged:
        command = ["git", "-c", f"safe.directory={dest.as_posix()}", "-C", str(dest)]
        shared.command_runner(hooks)([*command, "checkout", "--quiet", aged], capture_output=True, check=False)


def _update_vendor_nodes(
    exe: Path, folder: Path, *, hooks: shared.UpdateHooks | None = None, cooldown_days: int = 3
) -> None:
    """The vendor script's own custom nodes, updated here so their pulls respect the cooldown."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, url in managed_nodes(exe):
        node = folder / name
        if (node / ".git").is_dir():
            print(f"[*] Updating {name}...")
            try:
                pull_checkout(node, hooks=hooks, cooldown_days=cooldown_days)
            except subprocess.SubprocessError:
                print(f"[INFO] Status: {name} pull failed; update it manually")
        elif node.exists():
            print(f"[WARN] {name}: not a git checkout, skipping")
        else:
            print(f"[*] Installing {name}...")
            _install_vendor_node(name, url, folder, hooks=hooks, cooldown_days=cooldown_days)


def _aged_wheel(
    repo: str, filename: str, cooldown_days: int, *, hooks: shared.UpdateHooks | None = None
) -> shared.Asset | None:
    """The named wheel asset from the newest release outside the cooldown window."""
    tool = ToolSpec("sageattention", "", ReleaseType.RELEASE, repo=repo, cooldown_days=cooldown_days)
    releases = shared.json_fetcher(hooks)(f"{shared.github.API}/repos/{repo}/releases?per_page=20")
    if not isinstance(releases, list):
        return None
    for release in releases:
        if not isinstance(release, dict) or shared.release_too_young(tool, str(release.get("published_at", ""))):
            continue
        for item in release.get("assets") or []:
            if isinstance(item, dict) and item.get("name") == filename:
                asset: shared.Asset = {
                    "name": str(item["name"]),
                    "browser_download_url": str(item["browser_download_url"]),
                }
                return asset
    return None


def _update_sageattention(dest_dir: Path, *, hooks: shared.UpdateHooks | None = None, cooldown_days: int = 3) -> None:
    """The vendor wheel step, gated: install the newest wheel outside the cooldown window, never latest-by-default."""
    python = dest_dir / "python_env" / project_cfg.exe_name("python")
    if not python.is_file():
        print("[INFO] sageattention skipped: python_env not found")
        return
    run = shared.command_runner(hooks)
    arch = ""
    detect = dest_dir / "detect_gpu.py"
    if detect.is_file():
        found = run([str(python), str(detect)], capture_output=True, text=True, check=False, timeout=60)
        lines = found.stdout.strip().splitlines() if found.stdout.strip() else []
        arch = lines[-1].strip() if lines else ""
    _key, repo, filename = next(pair for pair in SAGE_WHEELS if pair[0] == arch or pair[0] == "")
    chosen = _aged_wheel(repo, filename, cooldown_days, hooks=hooks)
    if chosen is None:
        print(f"[INFO] sageattention skipped: no {filename} release at least {cooldown_days}d old")
        return
    folder = dest_dir / "_cooldown_wheels"
    try:
        wheel = shared.download_asset(chosen, folder, hooks=hooks)
        result = run(
            [str(python), "-m", "pip", "install", "--upgrade", "--force-reinstall", "--no-deps", "--quiet", str(wheel)],
            capture_output=True,
            text=True,
            check=False,
            timeout=600,
        )
        print(f"[INFO] sageattention {'is up to date' if not result.returncode else 'update failed'}")
    finally:
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)


def _core_is_current(command: list[str], local: str, aged: str, run: Callable[..., Any]) -> bool:
    """True when the checkout already sits at or past the aged commit."""
    return local == aged or (
        bool(local)
        and run([*command, "merge-base", "--is-ancestor", aged, "HEAD"], capture_output=True, check=False).returncode
        == 0
    )


def _print_batch_fields(local: str, latest: str, aged: str | None) -> None:
    """Local, upstream and cooldown-target commits for one bat check."""
    fields = [("Local commit", local or "NOT INSTALLED"), ("Upstream commit", latest)]
    if aged and aged != latest:
        fields.append(("Cooldown target", aged))
    print(render_fields(tuple(fields)))


def _finish_batch_state(
    tool: ToolSpec,
    folder: Path,
    drift: list[tuple[str, str, str, bool]],
    core_stale: bool,
    aged: str,
    latest: str,
    check_only: bool,
    summary: shared.UpdateSummary | None,
    *,
    hooks: shared.UpdateHooks | None = None,
) -> tuple[bool, str | None, str]:
    """Record and act on a stale core or drifted nodes. unfinished means the vendor run must still happen."""
    print("[INFO] Status: UPDATE AVAILABLE")
    if summary is not None:
        summary.record(tool, "available", f"{len(drift)} custom node(s) behind" if drift else "")
    if check_only:
        return True, None, latest
    _pull_drift(folder, drift, hooks=hooks, cooldown_days=tool.cooldown_days)
    if not core_stale and not any(entry[3] for entry in drift):
        print("[INFO] Status: UPDATED")
        return True, None, latest
    return False, aged, latest


def _vendor_batch_state(
    tool: ToolSpec,
    dest_dir: Path,
    exe: Path,
    check_only: bool,
    summary: shared.UpdateSummary | None,
    *,
    hooks: shared.UpdateHooks | None = None,
) -> tuple[bool, str | None, str]:
    """None-safe report of a vendor-managed checkout.

    True when the call is finished. otherwise the aged commit and branch head the vendor run must target.
    """
    if not tool.repo:
        print("[INFO] Status: APP UPDATE REQUIRED (no version feed; the app's own updater owns it)")
        if summary is not None:
            summary.record(tool, "app_update", "external updater; version check unavailable", actionable=True)
        return True, None, ""
    command = ["git", "-c", f"safe.directory={dest_dir.as_posix()}", "-C", str(dest_dir)]
    run = shared.command_runner(hooks)
    local = run([*command, "rev-parse", "HEAD"], capture_output=True, text=True, check=False).stdout.strip()
    entries = shared.branch_commits(tool, hooks=hooks)
    latest = str(entries[0]["sha"])
    aged = shared.aged_commit(tool, entries)
    _print_batch_fields(local, latest, aged)
    if aged is None:
        print(f"[INFO] {tool.name}: no commit at least {tool.cooldown_days}d old on {tool.branch}; deferred")
        if summary is not None:
            summary.record(tool, "current")
        return True, None, latest
    folder = dest_dir / tool.tracked_checkouts
    drift_fn = checkout_drift if hooks is None or hooks.checkout_drift is None else hooks.checkout_drift
    drift = drift_fn(folder, {name for name, _url in managed_nodes(exe)}, hooks=hooks) if tool.tracked_checkouts else []
    _report_drift(drift)
    core_current = _core_is_current(command, local, aged, run)
    core_stale = not core_current
    if not core_stale and not drift:
        print("[INFO] Status: UP TO DATE")
        if summary is not None:
            summary.record(tool, "current")
        return True, None, latest
    return _finish_batch_state(tool, folder, drift, core_stale, aged, latest, check_only, summary, hooks=hooks)


def _run_bat_update(
    tool: ToolSpec, dest_dir: Path, exe: Path, aged: str | None, head: str, *, hooks: shared.UpdateHooks | None = None
) -> int:
    """Mirror, aged pip constraints, vendor run, then the vendor node and wheel steps. Cleanup always runs."""
    mirror: Path | None = None
    constraints: Path | None = None
    filtered: Path | None = None
    try:
        if aged:
            mirror = _prepare_mirror(tool, dest_dir, aged, head, hooks=hooks)
            constraints, filtered = _prepare_pip_constraints(mirror, dest_dir, tool.cooldown_days, hooks=hooks)
        code = _run_updater(
            exe, dest_dir, hooks=hooks, mirror_url=mirror.as_posix() if mirror else None, constraints=constraints
        )
        if code == 0:
            _update_vendor_nodes(
                exe,
                dest_dir / (tool.tracked_checkouts or "custom_nodes"),
                hooks=hooks,
                cooldown_days=tool.cooldown_days,
            )
            _update_sageattention(dest_dir, hooks=hooks, cooldown_days=tool.cooldown_days)
        return code
    finally:
        if mirror is not None and mirror.exists():
            shutil.rmtree(mirror, onexc=clear_read_only, ignore_errors=True)
        for path in (constraints, filtered):
            if path is not None:
                path.unlink(missing_ok=True)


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
    handled, aged, head = _vendor_batch_state(tool, dest_dir, exe, check_only, summary, hooks=hooks)
    if handled:
        return
    if not exe.exists():
        raise shared.UpdateError(f"Updater not found: {exe}")
    try:
        code = _run_bat_update(tool, dest_dir, exe, aged, head, hooks=hooks)
    except _AgedPipUnavailableError as error:
        print(f"[INFO] {tool.name}: pip aged resolution unavailable ({error}); deferred, nothing installed")
        if summary is not None:
            summary.discard(tool)
            summary.record(tool, "current", "pip aged resolution unavailable")
        return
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
