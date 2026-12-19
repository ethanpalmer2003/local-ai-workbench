"""Build a disposable checkout for one exercise, prove the starting state, and refuse a leaking copy.

Bug hunt and feature implementation share this sandbox. The caller names the edits that create the
starting state, a probe script that must fail there, the needles that must not reach the copy, and
the prompt the agent receives. Deleting the copy reverts every agent change. Each exercise copy also
hides review records and all exercise harnesses from whichever sibling runs it.
"""

import hashlib
import os
import shutil
import subprocess
import tempfile
import textwrap
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import TEXT_SUFFIXES

HIDDEN_PARTS = frozenset({"__pycache__", ".pytest_cache", ".ruff_cache", "agent-state"})


def _prefix(path: Path) -> str:
    return project_cfg.repo_relative(path) + "/"


EXERCISE_HIDDEN_PREFIXES = (
    project_cfg.repo_relative(project_cfg.REVIEWS_PAGE),
    project_cfg.repo_relative(project_cfg.GENERATED_DEFAULT_STACK_PAGE),
    _prefix(project_cfg.BENCHMARKS_DIR / "exercise"),
    _prefix(project_cfg.BENCHMARKS_DIR / "bug_hunt"),
    _prefix(project_cfg.BENCHMARKS_DIR / "feature_impl"),
    ".qmd/",
)
EXERCISE_HIDDEN_FILES = frozenset(project_cfg.repo_relative(path) for path in project_cfg.EXERCISE_BENCHMARK_TESTS)
VENV_PYTHON = project_cfg.VENV_PYTHON


def benchmark_prompt(name: str, **values: str) -> str:
    """Render one benchmark prompt template, filling the shared sandbox rules too."""
    rules = (project_cfg.BENCHMARK_TEMPLATES_DIR / "SANDBOX-RULES.md").read_text(encoding="utf-8")
    values = {"rules": rules.split("\n\n", 1)[1].rstrip("\n"), **values}
    text = (project_cfg.BENCHMARK_TEMPLATES_DIR / name).read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


EXERCISE_HEADER = benchmark_prompt("EXERCISE-HEADER.md")


@dataclass
class Workspace:
    """One prepared disposable checkout and the task an agent receives in it."""

    home: Path
    root: Path
    commit: str
    prompt_text: str
    error: str
    probe_log: str

    def prompt(self) -> str:
        return self.prompt_text

    def remove(self) -> None:
        """Remove the workspace, reverting every agent change."""
        shutil.rmtree(self.home, ignore_errors=True)


def _git(*args: str) -> subprocess.CompletedProcess[bytes]:
    """Run git in the real checkout from one place."""
    return subprocess.run(["git", "-C", str(project_cfg.BASE_DIR), *args], capture_output=True, check=False)


def _repo_commit() -> str:
    """The commit the sandbox was copied from."""
    result = _git("rev-parse", "HEAD")
    if result.returncode != 0:
        raise RuntimeError(f"git rev-parse HEAD failed: {result.stderr.decode('utf-8', errors='replace')}")
    return result.stdout.decode("utf-8", errors="replace").strip()


def _repo_clean() -> bool:
    """Whether the tracked tree and index match HEAD, so a snapshot names one state."""
    result = _git("status", "--porcelain")
    if result.returncode != 0:
        raise RuntimeError(f"git status failed: {result.stderr.decode('utf-8', errors='replace')}")
    return not result.stdout.strip()


def _tracked_names() -> list[str]:
    """Every tracked path, in git's order."""
    result = _git("ls-files", "-z")
    if result.returncode != 0:
        raise RuntimeError(f"git ls-files failed: {result.stderr.decode('utf-8', errors='replace')}")
    return [name for name in result.stdout.decode("utf-8", errors="replace").split("\0") if name]


def _copy_tracked(root: Path, hidden_prefixes: tuple[str, ...] = (), hidden_files: frozenset[str] = frozenset()) -> int:
    """Copy the tracked tree except the caller's hidden prefixes and files."""
    copied = 0
    for name in _tracked_names():
        if name in hidden_files or any(name == prefix or name.startswith(prefix) for prefix in hidden_prefixes):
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


def apply_edits(root: Path, edits: tuple[tuple[str, str, str], ...]) -> None:
    """Apply (path, old, new) exact source edits in the copied checkout."""
    for path, old, new in edits:
        replace_once(root / path, old, new)


def _write_instructions(root: Path, header: str = EXERCISE_HEADER) -> None:
    """Put the sandbox rules above the repository's own agent instructions."""
    path = root / "AGENTS.md"
    source = root / ".agents" / "AGENTS.md"
    original = source.read_text(encoding="utf-8") if source.is_file() else ""
    path.write_text(header + original, encoding="utf-8", newline="\n")


def _python_environment(root: Path) -> dict[str, str]:
    """The model-free run environment: the copy's imports, no inherited Python home."""
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PYTHONHOME", None)
    return env


def run_command(root: Path, argv: list[str], timeout: float = 300) -> subprocess.CompletedProcess[str]:
    """Run one command against the copy in the model-free environment."""
    return subprocess.run(
        argv,
        cwd=root,
        env=_python_environment(root),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def run_python(root: Path, script: str, timeout: float = 60) -> subprocess.CompletedProcess[str]:
    """Run one short script against the copy, outside the agent's view of the solver."""
    return run_command(root, [str(VENV_PYTHON), "-X", "utf8", "-c", textwrap.dedent(script).strip()], timeout)


def last_error_line(output: str) -> str:
    """The failure a person would paste, without the probe source the traceback quotes."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[-1] if lines else "the probe failed without a message"


def leak_candidates(root: Path, needles: list[str]) -> list[str]:
    """Strings that must not reach the copy: solution text, harness paths and the real root."""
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


def prepare_workspace(
    name: str,
    edits: Callable[[Path], None],
    probe: str,
    needles: list[str],
    prompt_text: str,
    hidden_prefixes: tuple[str, ...] = (),
    hidden_files: frozenset[str] = frozenset(),
    require_clean: bool = True,
    header: str = EXERCISE_HEADER,
) -> Workspace:
    """Copy, edit, probe, and refuse to hand over a leaking or non-failing copy."""
    if require_clean and not _repo_clean():
        raise RuntimeError("The real checkout is dirty; commit or stash it before an exercise run.")
    commit = _repo_commit()
    home = Path(tempfile.gettempdir()) / "opencode" / "exercise" / f"{name}-{uuid4().hex[:10]}"
    home.mkdir(parents=True)
    root = home / "workspace"
    root.mkdir()
    try:
        _copy_tracked(root, hidden_prefixes, hidden_files)
        edits(root)
        _write_instructions(root, header)
        result = run_python(root, probe)
        probe_log = result.stdout + result.stderr
        if result.returncode == 0:
            raise RuntimeError(f"{name} did not fail its probe in the copy")
        leaks = leak_candidates(root, needles)
        if leaks:
            raise RuntimeError("The copy leaks the solution: " + "; ".join(leaks))
        return Workspace(home, root, commit, prompt_text, last_error_line(probe_log), probe_log)
    except BaseException:
        shutil.rmtree(home, ignore_errors=True)
        raise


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
