"""Batch and shell wrapper rules checked alongside the repository layout."""

import re
from pathlib import Path

from src.config import project_config as project_cfg
from src.shared.file_sets import tracked_files
from src.tools.maintenance.batch_commands import SPECIAL_BATCHES, WINDOWS_ONLY_BATCHES

RUNNER_CALL = re.compile(r'call\s+"%~dp0[^"]*_run\.bat"', re.IGNORECASE)
VENV_PYTHON = re.compile(r"\.venv[\\/](?:Scripts[\\/]python\.exe|bin[\\/]python)", re.IGNORECASE)
COMMENT_LINE = re.compile(r"^\s*(?:rem\b|::)", re.IGNORECASE)
ROOT_CHECK_OWNER = "scripts/windows/_root.bat"
ROOT_CHECK_CALL = re.compile(r"_root\.bat", re.IGNORECASE)
REACHES_ROOT_CHECK = re.compile(r"_run\.bat|comfyui_bootstrap\.bat", re.IGNORECASE)


def _executed_lines(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not COMMENT_LINE.match(line))


def _batch_delegates(relative: str) -> bool:
    path = project_cfg.BASE_DIR / relative
    return bool(RUNNER_CALL.search(_executed_lines(path.read_text(encoding="utf-8-sig"))))


def _batch_runs_alone() -> frozenset[str]:
    """Hand-written batches and root runners that do not delegate to _run.bat."""
    candidates = {f"{tree}/windows/{path}.bat" for tree, path in SPECIAL_BATCHES}
    for root in project_cfg.BATCH_DIRS:
        windows = root / "windows"
        if windows.is_dir():
            candidates.update(path.relative_to(project_cfg.BASE_DIR).as_posix() for path in windows.glob("_*.bat"))
    return frozenset(
        relative
        for relative in candidates
        if (project_cfg.BASE_DIR / relative).is_file() and not _batch_delegates(relative)
    )


BATCH_RUNS_ALONE = _batch_runs_alone()


BARE_PAUSE = re.compile(r"^pause\b", re.IGNORECASE)
PAUSE_HELPER = "src.shared.batch_pause"
WINDOWS_ONLY_FILES = frozenset(
    f"{tree}/{folder}/{name}{suffix}"
    for tree, name in WINDOWS_ONLY_BATCHES
    for folder, suffix in (("windows", ".bat"), ("linux", ".sh"))
)


def _batch_pause_issue(relative: str, text: str) -> list[str]:
    """A batch waits for Enter through the shared pause settings, never with a bare pause."""
    if relative in WINDOWS_ONLY_FILES:
        return []
    for line in text.splitlines():
        if not COMMENT_LINE.match(line) and BARE_PAUSE.match(line.strip()):
            return [f"Batch pauses without the shared pause settings: {relative}"]
    if relative == "scripts/windows/_run.bat" and PAUSE_HELPER not in text:
        return [f"Batch runner must use {PAUSE_HELPER}: {relative}"]
    return []


def _shell_wait_issue(relative: str, text: str) -> list[str]:
    """A shell wrapper waits for Enter through the shared pause settings."""
    if relative in WINDOWS_ONLY_FILES or 'exec "' in text:
        return []
    if PAUSE_HELPER not in text:
        return [f"Shell wrapper must use {PAUSE_HELPER}: {relative}"]
    return []


def _batch_runner_issues() -> list[str]:
    """A batch sets RUN_MODULE and calls the runner. It never repeats what the runner covers."""
    issues = []
    for path in tracked_files():
        if path.suffix != ".bat" or not any(path.is_relative_to(root) for root in project_cfg.BATCH_DIRS):
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        text = path.read_text(encoding="utf-8-sig")
        issues += _batch_runner_issue(relative, text)
        issues += _root_check_issue(relative, text)
        issues += _shell_mirror_issue(path, relative, text)
        issues += _batch_pause_issue(relative, text)
    for path in tracked_files():
        if path.suffix != ".sh" or not any(path.is_relative_to(root / "linux") for root in project_cfg.BATCH_DIRS):
            continue
        if path.name.startswith("_") and path.name != "_run.sh":
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        issues += _shell_wait_issue(relative, path.read_text(encoding="utf-8"))
    return issues


def _batch_runner_issue(relative: str, text: str) -> list[str]:
    if relative in BATCH_RUNS_ALONE:
        return []
    executed = _executed_lines(text)
    if not RUNNER_CALL.search(executed):
        return [f"Batch hands no run to _run.bat: {relative}"]
    if VENV_PYTHON.search(executed):
        return [f"Batch runs the venv python itself instead of only _run.bat: {relative}"]
    return []


RUN_MODULE_VALUE = re.compile(r'RUN_MODULE="?([A-Za-z_][\w.]*(?:[ \t]+[^\s"]+)*)"?', re.MULTILINE)


def _shell_mirror_issue(path: Path, relative: str, text: str) -> list[str]:
    """The Linux shell mirror exists and names the same RUN_MODULE as its Windows batch."""
    if relative in WINDOWS_ONLY_FILES:
        return []
    parts = relative.split("/")
    if len(parts) >= 3 and parts[0] in {"bin", "scripts"} and parts[1] == "windows":
        mirror = (
            path.parents[len(parts) - 1] / parts[0] / "linux" / "/".join(parts[2:]).removesuffix(".bat")
        ).with_suffix(".sh")
    else:
        mirror = path.with_suffix(".sh")
    if not mirror.is_file():
        return [f"Batch has no shell mirror: {relative}"]
    expected = RUN_MODULE_VALUE.search(text)
    if expected is None:
        return []
    actual = RUN_MODULE_VALUE.search(mirror.read_text(encoding="utf-8"))
    if actual is None or actual.group(1).strip() != expected.group(1).strip():
        return [f"Shell mirror RUN_MODULE differs from its batch: {relative}"]
    return []


def _root_check_issue(relative: str, text: str) -> list[str]:
    """A batch that skips the runner and the bootstrap must call the shared root check itself."""
    if relative == ROOT_CHECK_OWNER or ROOT_CHECK_CALL.search(_executed_lines(text)):
        return []
    if REACHES_ROOT_CHECK.search(_executed_lines(text)):
        return []
    return [f"Batch neither calls _run.bat nor scripts/windows/_root.bat, so it never checks its root: {relative}"]
