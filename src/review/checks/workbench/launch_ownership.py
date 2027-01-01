"""Repo-wide launch ownership: root runners and shared guards own process replacement."""

import re
from collections.abc import Sequence
from pathlib import Path

from src.config import project_config as project_cfg

SCOPE_ROOTS = (project_cfg.SRC_DIR / "launchers", project_cfg.SRC_DIR / "shared")
POP = re.compile(r"\bsubprocess\.Popen\s*\(")
APPROVED_DIRECT_SPAWN = {
    "src/shared/launch_runner.py": "root batch runner executes the module under launch_guard",
    "src/shared/platform/terminal.py": "platform visible-console helper",
    "src/shared/platform/windows/launch.py": "platform launch primitive",
    "src/shared/platform/linux/launch.py": "platform launch primitive",
    "src/launchers/llamacpp/llamacpp_terminal.py": "launch_util child terminal wrapper",
    "src/launchers/workbench/harness/harnesses.py": "workbench harness manager stops the prior harness first",
    "src/launchers/speech/asr/shared/streaming/vad.py": "per-stream VAD worker",
    "src/launchers/speech/asr/shared/streaming/websocket_stream.py": "per-stream ASR worker",
    "src/launchers/coding_agent/freehand.py": "desktop harness child under workbench or batch ownership",
    "src/launchers/coding_agent/nonlocal_agent.py": "desktop harness child under workbench or batch ownership",
    "src/launchers/workbench/launch.py": "headless workbench start hands off to the launch registry",
}
ROOT_RUNNERS = {
    "scripts/windows/_run.bat": "src.shared.launch_runner",
    "scripts/linux/_run.sh": "src.shared.launch_runner",
    "scripts/windows/browser/comfyui/comfyui_bootstrap.bat": "src.shared.launch_runner",
    "src/launchers/workbench/launch.py": "src.shared.launch_runner",
}
GUARD_OWNERS = {
    "src/launchers/launch_util.py": ("launch_guard.replace_existing", "launch_guard.record_launch"),
    "src/shared/launch_runner.py": ("launch_guard.replace_existing", "launch_guard.record_launch"),
}


GUARD_SOURCE = project_cfg.repo_relative(project_cfg.SHARED_DIR / "launch_guard.py")


def _relative(path: Path) -> str:
    try:
        return path.relative_to(project_cfg.BASE_DIR).as_posix()
    except ValueError:
        return path.as_posix()


def _python_files() -> list[Path]:
    files: list[Path] = []
    for root in SCOPE_ROOTS:
        if root.is_dir():
            files.extend(path for path in root.rglob("*.py") if path.is_file())
    return sorted(files)


def _file_issues(relative: str, text: str) -> list[str]:
    """One scoped source file against the shared launch ownership rules."""
    issues: list[str] = []
    if POP.search(text) and relative not in APPROVED_DIRECT_SPAWN:
        issues.append(f"{relative}: direct subprocess.Popen bypasses the shared launch guard")
    if relative != GUARD_SOURCE and ("def replace_existing" in text or "def prune_stale_launchers" in text):
        issues.append(f"{relative}: launcher-specific takeover belongs in launch_guard")
    if relative in GUARD_OWNERS:
        for marker in GUARD_OWNERS[relative]:
            if marker not in text:
                issues.append(f"{relative}: missing {marker}")
    if relative in ROOT_RUNNERS:
        runner = ROOT_RUNNERS[relative]
        if runner not in text or "--identity" not in text:
            issues.append(f"{relative}: must run through {runner} with --identity")
    return issues


def _in_scope(relative: str) -> bool:
    return relative in ROOT_RUNNERS or relative.startswith(("src/launchers/", "src/shared/"))


def _targets(paths: Sequence[str] | None) -> list[Path]:
    if paths is None:
        targets = _python_files()
        targets.extend(
            project_cfg.BASE_DIR / relative for relative in ROOT_RUNNERS if (project_cfg.BASE_DIR / relative).is_file()
        )
        return targets
    targets = []
    for raw in paths:
        target = project_cfg.BASE_DIR / raw
        if target.is_file() and target.suffix in {".py", ".bat", ".sh"} and _in_scope(raw):
            targets.append(target)
    return targets


def launch_ownership_issues(paths: Sequence[str] | None = None) -> list[str]:
    """Every launcher routes process starts and takeover through the shared root owners."""
    issues: list[str] = []
    for path in sorted(set(_targets(paths))):
        relative = _relative(path)
        issues.extend(_file_issues(relative, path.read_text(encoding="utf-8", errors="replace")))
    return issues
