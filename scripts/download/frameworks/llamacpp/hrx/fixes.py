"""Reapply the local HRX fixes, and say which upstream has already made unnecessary.

Each fix is a small patch against one HRX checkout plus a marker that proves the fix is present.
After an upstream merge the check reports `applied` when the marker is in the tree, `needed` when
the patch still applies, and `drifted` when the code moved. A person then decides whether the fix
still applies. `ensure()` runs inside the build so an update reapplies what is still needed.
"""

import argparse
import json
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.download.frameworks import update_shared as updater
from scripts.download.frameworks.llamacpp.hrx.tools import hrx_tools

FIXES_DIR = Path(__file__).with_name("fixes")
RECORDS_PATH = FIXES_DIR / "fixes.json"
GitRunner = Callable[..., subprocess.CompletedProcess[str]]


class FixState(str, Enum):
    APPLIED = "applied"
    NEEDED = "needed"
    DRIFTED = "drifted"
    MISSING = "missing"


@dataclass(frozen=True)
class Fix:
    identity: str
    repository: str
    marker_file: str
    marker: str
    patch: Path
    reason: str
    required: bool = False


@dataclass(frozen=True)
class FixEnvironment:
    """Checkouts and the git command the state checks run against."""

    roots: Mapping[str, Path]
    git: GitRunner


def _roots() -> dict[str, Path]:
    """The three checkouts a fix can touch."""

    return {tool.name.rsplit("/", 1)[-1]: project_cfg.framework_install_dir(tool.name) for tool in hrx_tools()}


def _records() -> tuple[Fix, ...]:
    raw = json.loads(RECORDS_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("Expected a JSON array")
    return tuple(
        Fix(
            identity=str(item["id"]),
            repository=str(item["repository"]),
            marker_file=str(item["marker_file"]),
            marker=str(item["marker"]),
            patch=FIXES_DIR / str(item["patch"]),
            reason=str(item["reason"]),
            required=bool(item.get("required", False)),
        )
        for item in raw
    )


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)


def _environment(root_map: Mapping[str, Path] | None = None, git: GitRunner = _git) -> FixEnvironment:
    return FixEnvironment(_roots() if root_map is None else root_map, git)


def repository_for(directory: Path, *, root_map: Mapping[str, Path] | None = None) -> str | None:
    """The registry checkout name for a framework directory, when it is one of the HRX roots."""
    roots = _roots() if root_map is None else root_map
    resolved = directory.resolve()
    for name, root in roots.items():
        if root.resolve() == resolved:
            return name
    return None


def _state(fix: Fix, env: FixEnvironment | None = None) -> FixState:
    """`applied` by marker, else `needed` when the patch applies, else `drifted`."""
    resolved = _environment() if env is None else env
    root = resolved.roots.get(fix.repository)
    if root is None:
        raise updater.UpdateError(f"Fix {fix.identity} names an unknown repository: {fix.repository}")
    if not root.is_dir():
        return FixState.MISSING
    marker_path = root / fix.marker_file
    if marker_path.is_file() and fix.marker in marker_path.read_text(encoding="utf-8", errors="replace"):
        return FixState.APPLIED
    if resolved.git(root, "apply", "--check", str(fix.patch)).returncode == 0:
        return FixState.NEEDED
    return FixState.DRIFTED


def _apply(fix: Fix, env: FixEnvironment | None = None) -> None:
    resolved = _environment() if env is None else env
    root = resolved.roots[fix.repository]
    result = resolved.git(root, "apply", str(fix.patch))
    if result.returncode != 0:
        raise updater.UpdateError(f"Fix {fix.identity} failed to apply: {result.stderr.strip()}")


def _applied(repository: str, resolved: FixEnvironment, records: Sequence[Fix]) -> list[Fix]:
    return [fix for fix in records if fix.repository == repository and _state(fix, resolved) is FixState.APPLIED]


def reverse_ready(
    repository: str, *, fix_records: Sequence[Fix] | None = None, env: FixEnvironment | None = None
) -> bool:
    """True when every applied registry patch for a checkout can be reverted cleanly."""
    resolved = _environment() if env is None else env
    root = resolved.roots.get(repository)
    records = _records() if fix_records is None else fix_records
    if root is None:
        return False
    applied = _applied(repository, resolved, records)
    if not applied:
        return False
    return all(resolved.git(root, "apply", "-R", "--check", str(fix.patch)).returncode == 0 for fix in applied)


def revert(repository: str, *, fix_records: Sequence[Fix] | None = None, env: FixEnvironment | None = None) -> int:
    """Revert applied registry patches before a source update. Return the count that failed."""
    resolved = _environment() if env is None else env
    root = resolved.roots.get(repository)
    records = _records() if fix_records is None else fix_records
    if root is None:
        print(f"[WARN] fix registry has no checkout named {repository}")
        return 1
    failures = 0
    for fix in reversed(list(records)):
        if fix.repository != repository or _state(fix, resolved) is not FixState.APPLIED:
            continue
        result = resolved.git(root, "apply", "-R", str(fix.patch))
        if result.returncode:
            print(f"[WARN] fix {fix.identity}: could not revert for source update: {result.stderr.strip()}")
            failures += 1
        else:
            print(f"[INFO] fix {fix.identity}: reverted for source update")
    return failures


def ensure(
    required_only: bool = False, *, fix_records: Sequence[Fix] | None = None, env: FixEnvironment | None = None
) -> int:
    """Apply every fix that is still needed. Return the count that could not be applied."""
    resolved = _environment() if env is None else env
    failures = 0
    for fix in _records() if fix_records is None else fix_records:
        if required_only and not fix.required:
            continue
        current = _state(fix, resolved)
        if current is FixState.APPLIED:
            print(f"[OK] fix {fix.identity}: already present")
        elif current is FixState.NEEDED:
            try:
                _apply(fix, resolved)
            except updater.UpdateError as error:
                print(f"[FAIL] fix {fix.identity}: {error}")
                failures += 1
            else:
                print(f"[OK] fix {fix.identity}: reapplied")
        elif current is FixState.MISSING:
            print(f"[WARN] fix {fix.identity}: checkout is missing; clone HRX before applying")
            failures += 1
        else:
            print(
                f"[WARN] fix {fix.identity}: the patch no longer applies, so upstream changed "
                f"{fix.marker_file}; check whether the fix is still needed. Why: {fix.reason}"
            )
    return failures


def table(env: FixEnvironment | None = None) -> list[tuple[str, str, str, str]]:
    resolved = _environment() if env is None else env
    rows = []
    for fix in _records():
        rows.append((fix.identity, fix.repository, _state(fix, resolved).value, fix.reason))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="reapply every fix that is still needed")
    parser.add_argument("--revert", action="store_true", help="reverse applied fixes for a clean source update")
    args = parser.parse_args()
    for identity, repository, current, reason in table():
        print(f"[INFO] {identity}\t{repository}\t{current}\t{reason}")
    if args.revert:
        repositories = sorted({fix.repository for fix in _records()})
        return 1 if sum(revert(repository) for repository in repositories) else 0
    if not args.apply:
        return 0
    return 1 if ensure() else 0


if __name__ == "__main__":
    raise SystemExit(main())
