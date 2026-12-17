"""Machine folders a clone cannot see: install roots, model roots, loose state and stray root folders.

The content gate reads tracked files only. These rules read this machine, so they run by hand with
`python -m scripts.review --local` instead of in a commit hook.

root folders that hold runtime data or tool state rather than tracked files. Tool caches live under
  the state cache directory instead, so a .pytest_cache or .ruff_cache here is a finding. graphify-out is the
  junction the graph plugin's MCP server needs at its canonical path
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import tracked_files
from scripts.shared.section_output import emit_findings

REPORT_LIMIT = 60

RUNTIME_ROOTS = {
    "data",
    "frameworks",
    "trash",
    "graphify-out",
    ".git",
    ".venv",
    ".zed",
    ".commandcode",
    "node_modules",
    "__pycache__",
    "runs",
}


def _unowned_roots(root: Path, *, models: bool = False, components: Mapping[str, Any] | None = None) -> list[Path]:
    registry = project_cfg.COMPONENTS if components is None else components
    owned = {item.models_dir if models else item.framework_dir for item in registry.values()}
    allowed = {p.relative_to(root).parts[0] for p in owned if p.is_relative_to(root)}
    return [p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".") and p.name not in allowed]


def _install_root_issues() -> list[str]:
    if not project_cfg.FRAMEWORKS_DIR.is_dir():
        return []
    return [f"Unregistered install root: {p}" for p in _unowned_roots(project_cfg.FRAMEWORKS_DIR)]


def _model_root_warnings(root: Path | None = None, *, components: Mapping[str, Any] | None = None) -> list[str]:
    """A model folder no component owns is allowed: a download stages there before it is cataloged."""
    selected = project_cfg.HF_MODELS_DIR if root is None else root
    if not selected.is_dir():
        return []
    return [f"Unregistered model root: {p}" for p in _unowned_roots(selected, models=True, components=components)]


def _state_issues() -> list[str]:
    """Runtime state keeps folders. A loose script or output dump belongs in a run folder or trash."""
    issues: list[str] = []
    for root in (project_cfg.STATE_DIR, project_cfg.STATE_DIR / "cache"):
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir()):
            if entry.is_file():
                issues.append(f"Loose file in state: {entry.relative_to(project_cfg.BASE_DIR).as_posix()}")
    return issues


def _root_folder_issues(root: Path | None = None, *, tracked: Sequence[Path] | None = None) -> list[str]:
    """A workspace-root folder that holds no tracked file and is not a runtime root is a leftover."""
    base = project_cfg.BASE_DIR if root is None else root
    paths = tracked_files() if tracked is None else tracked
    tracked_roots = {path.relative_to(base).parts[0] for path in paths}
    return [
        f"Unexpected root folder: {entry.name} (no tracked file, not a runtime root)"
        for entry in sorted(base.iterdir())
        if entry.is_dir() and entry.name not in RUNTIME_ROOTS and entry.name not in tracked_roots
    ]


def main() -> int:
    issues = _install_root_issues() + _state_issues() + _root_folder_issues()
    warnings = _model_root_warnings()
    emit_findings(issues[:REPORT_LIMIT])
    emit_findings(warnings[:REPORT_LIMIT])
    print(f"[{'FAIL' if issues else 'OK'}] Local state: {len(issues)} issues, {len(warnings)} warning(s)")
    return int(bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
