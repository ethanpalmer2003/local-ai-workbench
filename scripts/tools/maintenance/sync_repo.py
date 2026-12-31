"""Keep a checkout on linear origin/main before edits and pushes."""

import argparse
import subprocess
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.cli import safe_console


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)


def _failure(result: subprocess.CompletedProcess[bytes]) -> str:
    detail = result.stderr.decode("utf-8", errors="replace").strip()
    return detail or f"exit {result.returncode}"


def _fetch(root: Path) -> bool:
    result = _git(root, "fetch", "--prune", "origin")
    if result.returncode:
        print(f"[FAIL] fetch origin: {_failure(result)}")
        return False
    return True


def _upstream(root: Path) -> bool:
    result = _git(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
    if result.returncode:
        print("[FAIL] branch has no upstream; set origin/main tracking first")
        return False
    return True


def _divergence(root: Path) -> tuple[int, int]:
    result = _git(root, "rev-list", "--left-right", "--count", "HEAD...@{upstream}")
    if result.returncode:
        raise RuntimeError(_failure(result))
    values = result.stdout.decode("utf-8", errors="replace").split()
    return int(values[0]), int(values[1])


def _dirty(root: Path) -> bool:
    result = _git(root, "status", "--porcelain")
    return result.returncode != 0 or bool(result.stdout.strip())


def _fetch_divergence(root: Path) -> tuple[int, int] | None:
    if not _fetch(root) or not _upstream(root):
        return None
    return _divergence(root)


def _fast_forward(root: Path, behind: int) -> int:
    result = _git(root, "merge", "--ff-only", "@{upstream}")
    if result.returncode:
        print(f"[FAIL] fast-forward failed: {_failure(result)}")
        return 1
    print(f"[OK] fast-forwarded {behind} upstream commit(s)")
    return 0


def _start(*, root: Path | None = None) -> int:
    """Fetch and fast-forward a clean checkout. refuse dirty or diverged trees."""
    base = project_cfg.BASE_DIR if root is None else root
    state = _fetch_divergence(base)
    if state is None:
        return 1
    ahead, behind = state
    if behind == 0:
        if _dirty(base):
            print("[FAIL] working tree has changes; commit or stash before starting")
            return 1
        suffix = f"; {ahead} local commit(s) ahead" if ahead else ""
        print(f"[OK] up to date with upstream{suffix}")
        return 0
    if ahead:
        print(f"[FAIL] diverged ({ahead} ahead, {behind} behind); run git rebase @{{upstream}} before editing")
        return 1
    if _dirty(base):
        print(f"[FAIL] behind upstream by {behind} commit(s) with local changes; clean the tree first")
        return 1
    return _fast_forward(base, behind)


def prepush(*, root: Path | None = None) -> int:
    """Fetch and refuse a push when upstream has commits the checkout lacks."""
    base = project_cfg.BASE_DIR if root is None else root
    state = _fetch_divergence(base)
    if state is None:
        return 1
    _ahead, behind = state
    if behind:
        print(f"[FAIL] upstream has {behind} new commit(s); rebase before pushing: git rebase @{{upstream}}")
        return 1
    return 0


def prepare_push(*, root: Path | None = None) -> int:
    """Integrate upstream without merge commits: fast-forward or rebase local commits."""
    base = project_cfg.BASE_DIR if root is None else root
    state = _fetch_divergence(base)
    if state is None:
        return 1
    ahead, behind = state
    if behind == 0:
        return 0
    if ahead == 0:
        return _fast_forward(base, behind)
    result = _git(base, "rebase", "@{upstream}")
    if result.returncode:
        print(f"[FAIL] rebase onto upstream failed: {_failure(result)}")
        return 1
    print(f"[OK] rebased {ahead} local commit(s) onto upstream")
    return 0


def main(argv: list[str] | None = None) -> int:
    safe_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("start", "prepush", "prepare-push"))
    args = parser.parse_args(argv)
    if args.command == "start":
        return _start()
    if args.command == "prepush":
        return prepush()
    return prepare_push()


if __name__ == "__main__":
    raise SystemExit(main())
