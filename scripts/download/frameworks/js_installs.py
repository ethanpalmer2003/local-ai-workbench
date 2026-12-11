"""Install JS packages into a prefix, Bun first with npm as the logged fallback.

Bun installs the pure-JS majority identically to npm. It fails where npm succeeds when a
package's install scripts build native addons against the Node ABI, when its postinstall
shells out to npm-specific tooling, or when peer resolution differs enough to matter. Those
are the minority case, so the order is Bun, then npm, with the fallback and its reason printed
where the update output already reports status. Prefix installs only: updating npm itself
stays with the toolchain owner.
"""

import shutil
import subprocess
from pathlib import Path

from scripts.config import project_config as project_cfg

FIX_HINT = (
    "Bun install failed; the usual causes are a native install script or a package expecting "
    "npm's resolution. Check `bun --version` and the registry, or install with npm and report "
    "the package so this stays a known fallback."
)


def bun_exe() -> str:
    """The real Bun executable: standalone install first, then the npm-layout sibling of the shim."""
    standalone = Path.home() / ".bun" / "bin" / project_cfg.exe_name("bun")
    if standalone.is_file():
        return str(standalone)
    shim = shutil.which("bun")
    if shim:
        installed = Path(shim).parent / "node_modules" / "bun" / "bin" / project_cfg.exe_name("bun")
        if installed.is_file():
            return str(installed)
    return shim or "bun"


def _npm_prefix() -> list[str]:
    """npm through Node instead of the Windows command wrapper."""
    npm = shutil.which("npm.cmd")
    if npm is None:
        raise FileNotFoundError("npm.cmd not found")
    return ["node", str(Path(npm).parent / "node_modules/npm/bin/npm-cli.js")]


def _run(argv: list[str]) -> bool:
    """Run one install command with inherited output. True when it exits clean."""
    try:
        return subprocess.run(argv, check=False).returncode == 0
    except OSError:
        return False


def _install_with(bun: str, dest: Path, specs: tuple[str, ...]) -> bool:
    return _run([bun, "add", "--cwd", str(dest), "--exact", *specs])


def install_exact(dest: Path, *specs: str) -> None:
    """Install exact package specs into dest, Bun first and npm on its failure.

    Raises CalledProcessError when both fail, so a broken update never reads as success.
    """
    dest.mkdir(parents=True, exist_ok=True)
    if _install_with(bun_exe(), dest, specs):
        return
    print(f"[WARN] Bun could not install {', '.join(specs)} into {dest}. {FIX_HINT}")
    print("[WARN] Falling back to npm for this install.")
    result = subprocess.run(
        [*_npm_prefix(), "install", "--prefix", str(dest), "--save-exact", "--no-audit", "--no-fund", *specs],
        check=False,
    )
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
