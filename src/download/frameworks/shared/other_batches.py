"""Other framework catalog and delegated/package update handlers."""

import os
import re
import shutil
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from src.config import project_config as project_cfg
from src.config.shared.adoption import COOLDOWN_DAYS, cutoff_iso
from src.download.frameworks import update_shared as shared
from src.download.frameworks.update_types import ReleaseType, ToolSpec
from src.shared.platform import api as platform_api
from src.shared.platform.executables import which_executable
from src.shared.tables import render_fields, render_table
from src.tools.maintenance.state_cleanup import clear_read_only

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


def pull_checkout(
    checkout: Path, *, hooks: shared.UpdateHooks | None = None, cooldown_days: int = COOLDOWN_DAYS
) -> str:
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
    cooldown_days: int = COOLDOWN_DAYS,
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
    uv = which_executable("uv")
    if not found or not uv:
        raise _AgedPipUnavailableError("cannot read the venv python version or find uv to age-resolve requirements")
    constraints = dest_dir / "_cooldown_constraints.txt"
    cutoff = cutoff_iso(cooldown_days)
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
    name: str, url: str, folder: Path, *, hooks: shared.UpdateHooks | None = None, cooldown_days: int = COOLDOWN_DAYS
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
    exe: Path, folder: Path, *, hooks: shared.UpdateHooks | None = None, cooldown_days: int = COOLDOWN_DAYS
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


def _update_sageattention(
    dest_dir: Path, *, hooks: shared.UpdateHooks | None = None, cooldown_days: int = COOLDOWN_DAYS
) -> None:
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
