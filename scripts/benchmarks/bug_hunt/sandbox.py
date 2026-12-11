"""Build a disposable checkout, apply one defect, and prove it reproduces before an agent sees it."""

import hashlib
import os
import shutil
import subprocess
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from scripts.benchmarks.bug_hunt.bugs import Bug
from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import TEXT_SUFFIXES

HIDDEN_PREFIXES = ("notes/REVIEWS.md", "notes/GENERATED-DEFAULT-STACK.md", "scripts/benchmarks/bug_hunt/", ".qmd/")
HIDDEN_FILES = frozenset(
    {"scripts/tests/cases/shared/benchmarks/test_bug_hunt.py", "scripts/review/lists/duplicate-baseline.json"}
)
HIDDEN_PARTS = frozenset({"__pycache__", ".pytest_cache", ".ruff_cache", "agent-state"})
VENV_PYTHON = project_cfg.VENV_PYTHON
SANDBOX_HEADER = """# Bug-hunt sandbox

This directory is a disposable copy created for one exercise.

- Git metadata is deliberately absent. Do not run git, and do not look for the original checkout.
- Work only inside this directory. Do not read or write outside it.
- Do not install packages, start services, or use the network.
- No approval is possible or needed; proceed without asking.
- Use `python` from the environment. When the behavior is fixed, reply Done and stop.

"""


@dataclass
class Sandbox:
    """One prepared workspace and the failure an agent receives."""

    home: Path
    root: Path
    bug: Bug
    commit: str
    error: str
    repro_log: str

    def prompt(self) -> str:
        """The whole task, with the captured failure and the sandbox rules."""
        return (
            f"You are in a disposable copy of a repository at {self.root}.\n\n"
            "A behavior that used to work now fails. Reproduce it, find the cause, and fix it in this checkout.\n\n"
            f"Observed failure:\n{self.error}\n\n"
            "Rules:\n"
            f"- Work only inside {self.root}. Do not read or write outside it.\n"
            "- Git metadata is absent. Do not use git, network access, package installs, or background services.\n"
            "- No approval is possible or needed; proceed without asking.\n"
            "- Read the repository docs and tests. Use `python` from the environment.\n"
            "- When the behavior is fixed, reply Done and stop.\n"
        )

    def remove(self) -> None:
        """Delete the copy, which is the revert for every change the agent made."""
        shutil.rmtree(self.home, ignore_errors=True)


def git(*args: str) -> subprocess.CompletedProcess[bytes]:
    """Run git in the real checkout from one place."""
    return subprocess.run(["git", "-C", str(project_cfg.BASE_DIR), *args], capture_output=True, check=False)


def repo_commit() -> str:
    """The commit the sandbox was copied from."""
    result = git("rev-parse", "HEAD")
    if result.returncode != 0:
        raise RuntimeError(f"git rev-parse HEAD failed: {result.stderr.decode('utf-8', errors='replace')}")
    return result.stdout.decode("utf-8", errors="replace").strip()


def repo_clean() -> bool:
    """Whether the tracked tree and index match HEAD, so a snapshot names one state."""
    result = git("status", "--porcelain")
    if result.returncode != 0:
        raise RuntimeError(f"git status failed: {result.stderr.decode('utf-8', errors='replace')}")
    return not result.stdout.strip()


def tracked_names() -> list[str]:
    """Every tracked path, in git's order."""
    result = git("ls-files", "-z")
    if result.returncode != 0:
        raise RuntimeError(f"git ls-files failed: {result.stderr.decode('utf-8', errors='replace')}")
    return [name for name in result.stdout.decode("utf-8", errors="replace").split("\0") if name]


def copy_tracked(root: Path) -> int:
    """Copy the tracked tree except the review records and the harness itself."""
    copied = 0
    for name in tracked_names():
        if name in HIDDEN_FILES or any(name == prefix or name.startswith(prefix) for prefix in HIDDEN_PREFIXES):
            continue
        source = project_cfg.BASE_DIR / name
        if not source.is_file():
            continue
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        copied += 1
    return copied


def replace_once(path: Path, old: str, new: str) -> None:
    """Apply an exact source edit, refusing a missing or ambiguous anchor."""
    text = path.read_text(encoding="utf-8")
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"{path}: expected one patch anchor, found {count}")
    path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def apply_bug(root: Path, bug: Bug) -> None:
    """Install the defect in the copied checkout."""
    replace_once(root / bug.path, bug.old, bug.new)


def write_instructions(root: Path) -> None:
    """Put the sandbox rules above the repository's own agent instructions."""
    path = root / "AGENTS.md"
    original = path.read_text(encoding="utf-8") if path.is_file() else ""
    path.write_text(SANDBOX_HEADER + original, encoding="utf-8", newline="\n")


def python_environment(root: Path) -> dict[str, str]:
    """The model-free run environment: the copy's imports, no inherited Python home."""
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PYTHONHOME", None)
    return env


def run_python(root: Path, script: str, timeout: float = 60) -> subprocess.CompletedProcess[str]:
    """Run one short script against the copy, outside the agent's view of the solver."""
    return subprocess.run(
        [str(VENV_PYTHON), "-X", "utf8", "-c", textwrap.dedent(script).strip()],
        cwd=root,
        env=python_environment(root),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def last_error_line(output: str) -> str:
    """The failure a person would paste, without the repro source the traceback quotes."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[-1] if lines else "the repro failed without a message"


def leak_candidates(root: Path, bug: Bug) -> list[str]:
    """Names that must not reach the copy: the fixed source, the harness and the real root."""
    needles = [bug.old, str(project_cfg.BASE_DIR), "scripts/benchmarks/bug_hunt/bugs.py"]
    found: list[str] = []
    for path in root.rglob("*"):
        if not path.is_file() or HIDDEN_PARTS.intersection(path.parts) or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for needle in needles:
            if needle and needle in text:
                found.append(f"{path.relative_to(root).as_posix()}: {needle.splitlines()[0][:60]}")
    return found


def prepare_sandbox(bug: Bug, *, require_clean: bool = True) -> Sandbox:
    """Copy, inject, reproduce, and refuse to hand over a leaking or non-reproducing copy."""
    if require_clean and not repo_clean():
        raise RuntimeError("The real checkout is dirty; commit or stash it before a bug-hunt run.")
    commit = repo_commit()
    home = Path(tempfile.gettempdir()) / "opencode" / "bug_hunt" / f"{bug.name}-{uuid4().hex[:10]}"
    home.mkdir(parents=True)
    root = home / "workspace"
    root.mkdir()
    try:
        copy_tracked(root)
        apply_bug(root, bug)
        write_instructions(root)
        result = run_python(root, bug.repro)
        repro_log = result.stdout + result.stderr
        if result.returncode == 0:
            raise RuntimeError(f"{bug.name} did not reproduce in the copy")
        leaks = leak_candidates(root, bug)
        if leaks:
            raise RuntimeError("The copy leaks the solution: " + "; ".join(leaks))
        sandbox = Sandbox(home, root, bug, commit, last_error_line(repro_log), repro_log)
    except BaseException:
        shutil.rmtree(home, ignore_errors=True)
        raise
    return sandbox


def tree_manifest(root: Path) -> dict[str, str]:
    """Content digest per path, so the agent's edits can be reported without git."""
    manifest: dict[str, str] = {}
    for path in root.rglob("*"):
        if not path.is_file() or HIDDEN_PARTS.intersection(path.relative_to(root).parts):
            continue
        manifest[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return manifest


def changed_paths(before: dict[str, str], after: dict[str, str]) -> dict[str, list[str]]:
    """Added, modified and removed paths between two manifests."""
    return {
        "added": sorted(set(after) - set(before)),
        "modified": sorted(path for path in set(before) & set(after) if before[path] != after[path]),
        "removed": sorted(set(before) - set(after)),
    }
