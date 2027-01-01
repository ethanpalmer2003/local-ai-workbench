"""Install JS packages into a prefix, Bun first with npm as the logged fallback.

Bun installs the pure-JS majority identically to npm. It fails where npm succeeds when a
package's install scripts build native addons against the Node ABI, when its postinstall
shells out to npm-specific tooling, or when peer resolution differs enough to matter. Those
are the minority case, so the order is Bun, then npm, with the fallback and its reason printed
where the update output already reports status. Prefix installs only: updating npm itself
stays with the toolchain owner.
"""

import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.config import project_config as project_cfg
from src.shared.platform.executables import which_executable


@dataclass(frozen=True)
class JsInstallHooks:
    """Install command collaborators a test can supply without module patches."""

    bun_exe: Callable[[], str] | None = None
    run: Callable[..., Any] | None = None
    npm_prefix: Callable[[], list[str]] | None = None


FIX_HINT = (
    "Bun install failed; the usual causes are a native install script or a package expecting "
    "npm's resolution. Check `bun --version` and the registry, or install with npm and report "
    "the package so this stays a known fallback."
)


def bun_exe() -> str:
    """The real Bun executable: workspace copy, then standalone, then the npm-layout sibling."""
    workspace = project_cfg.TOOL_BIN_DIR / project_cfg.exe_name("bun")
    if workspace.is_file():
        return str(workspace)
    standalone = Path.home() / ".bun" / "bin" / project_cfg.exe_name("bun")
    if standalone.is_file():
        return str(standalone)
    shim = which_executable("bun")
    if shim:
        installed = Path(shim).parent / "node_modules" / "bun" / "bin" / project_cfg.exe_name("bun")
        if installed.is_file():
            return str(installed)
    return shim or "bun"


def _npm_prefix() -> list[str]:
    """npm through Node instead of the Windows command wrapper."""
    npm = which_executable("npm.cmd")
    if npm is None:
        raise FileNotFoundError("npm.cmd not found")
    return ["node", str(Path(npm).parent / "node_modules/npm/bin/npm-cli.js")]


def _run(argv: list[str]) -> bool:
    """Run one install command with inherited output. True when it exits clean."""
    try:
        return subprocess.run(argv, check=False).returncode == 0
    except OSError:
        return False


def _install_with(bun: str, dest: Path, specs: tuple[str, ...], *, runner: Callable[..., Any] | None = None) -> bool:
    command = [bun, "add", "--cwd", str(dest), "--exact", *specs]
    if runner is None:
        return _run(command)
    try:
        return runner(command, check=False).returncode == 0
    except OSError:
        return False


def install_exact(dest: Path, *specs: str, hooks: JsInstallHooks | None = None) -> None:
    """Install exact package specs into dest, Bun first and npm on its failure.

    Raises CalledProcessError when both fail, so a broken update never reads as success.
    """
    dest.mkdir(parents=True, exist_ok=True)
    bun = (bun_exe if hooks is None or hooks.bun_exe is None else hooks.bun_exe)()
    runner = None if hooks is None else hooks.run
    if _install_with(bun, dest, specs, runner=runner):
        return
    print(f"[WARN] Bun could not install {', '.join(specs)} into {dest}. {FIX_HINT}")
    print("[WARN] Falling back to npm for this install.")
    prefix = (_npm_prefix if hooks is None or hooks.npm_prefix is None else hooks.npm_prefix)()
    command = [*prefix, "install", "--prefix", str(dest), "--save-exact", "--no-audit", "--no-fund", *specs]
    result = (subprocess.run if runner is None else runner)(command, check=False)
    if result.returncode != 0:
        raise subprocess.CalledProcessError(result.returncode, "npm fallback install")
    print(f"[WARN] npm fallback completed {', '.join(specs)}; Bun still needs the fix above.")


def remove(dest: Path, *names: str) -> None:
    """Remove packages from dest, Bun first and npm on its failure."""
    if not names:
        return
    bun = bun_exe()
    if _run([bun, "remove", "--cwd", str(dest), *names]):
        return
    print(f"[WARN] Bun could not remove {', '.join(names)} from {dest}. {FIX_HINT}")
    print("[WARN] Falling back to npm for this removal.")
    result = subprocess.run(
        [*_npm_prefix(), "uninstall", "--prefix", str(dest), "--no-audit", "--no-fund", *names], check=False
    )
    if result.returncode != 0:
        raise subprocess.CalledProcessError(result.returncode, "npm fallback uninstall")
    print(f"[WARN] npm fallback completed removal of {', '.join(names)}; Bun still needs the fix above.")
