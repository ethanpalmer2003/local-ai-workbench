"""Machine folders a clone cannot see, plus hub cache and expired trash warnings. Runs with `--local` only.

Hub cache and expired trash warn here and never delete. Pruning stays a separate decision.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import tracked_files, tracked_text_files
from scripts.shared.io.paths import display_path
from scripts.shared.io.sizes import human_size
from scripts.shared.section_output import emit_capped
from scripts.tools.maintenance import cleanup, state_cleanup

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
    ".opencode",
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
    """A model folder no component covers is allowed: a download stages there before it is cataloged."""
    selected = project_cfg.HF_MODELS_DIR if root is None else root
    if not selected.is_dir():
        return []
    return [f"Unregistered model root: {p}" for p in _unowned_roots(selected, models=True, components=components)]


def _state_issues() -> list[str]:
    """Runtime state keeps folders. A loose script or output dump belongs in a run folder or trash."""
    issues: list[str] = []
    for root in (
        project_cfg.STATE_DIR,
        project_cfg.FRAMEWORK_STATE_DIR,
        project_cfg.SHARED_STATE_ROOT,
        project_cfg.CACHE_DIR,
    ):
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
        f"Unexpected root folder: {entry.relative_to(base).as_posix()} (no tracked file, not a runtime root)"
        for entry in sorted(base.iterdir())
        if entry.is_dir() and entry.name not in RUNTIME_ROOTS and entry.name not in tracked_roots
    ]


HUB_META = frozenset({"CACHEDIR.TAG", "version_diffusers_cache.txt"})


def _tracked_reference_text() -> str:
    chunks: list[str] = []
    for relative in tracked_text_files(project_cfg.BASE_DIR):
        try:
            chunks.append((project_cfg.BASE_DIR / relative).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return "\n".join(chunks)


def _hub_cache_status(entry: Path, references: str) -> str:
    snapshots = entry / "snapshots"
    if snapshots.is_dir():
        paths = list(snapshots.rglob("*"))
        if any(path.is_file() and path.name.endswith(".partial") for path in paths):
            return "partial"
        if any(path.is_symlink() and not path.exists() for path in paths):
            return "dangling"
    parts = entry.name.split("--", 2)
    if len(parts) == 3 and parts[0] in {"models", "datasets", "spaces"}:
        repo_id = f"{parts[1]}/{parts[2]}"
        if repo_id.lower() in references:
            return "referenced"
        registries = sorted(entry.glob(".*_registry.json"))
        if registries:
            owners = ", ".join(
                path.name.removesuffix(".json").strip(".").removesuffix("_registry").replace("_", " ").title()
                for path in registries
            )
            return f"registered by {owners}"
        return "unreferenced"
    return "unclassified"


def _hub_cache_warnings(root: Path | None = None, *, references: str | None = None) -> list[str]:
    """Report each Hugging Face Hub cache entry and whether tracked configs or registries name it."""
    selected = project_cfg.HF_HOME_DIR / "hub" if root is None else root
    if not selected.is_dir():
        return []
    text = _tracked_reference_text().lower() if references is None else references.lower()
    warnings: list[str] = []
    for entry in sorted(selected.iterdir()):
        if not entry.is_dir() or entry.name in HUB_META or entry.name.startswith("."):
            continue
        status = _hub_cache_status(entry, text)
        size = state_cleanup.path_size(entry)
        warnings.append(f"Hub cache {status}: {display_path(entry)} ({human_size(size)})")
    return warnings


def _trash_warnings(trash_root: Path | None = None) -> list[str]:
    """Dated trash past the two day expiry. Warning only. The owner decides when trash empties."""
    return [
        (
            f"Expired trash folder: {folder.relative_to(project_cfg.BASE_DIR).as_posix()} "
            f"({human_size(size)} past the {cleanup.TRASH_DAYS} day expiry)"
        )
        for folder, size in cleanup.expired_trash(trash_root)
    ]


def main() -> int:
    issues = _install_root_issues() + _state_issues() + _root_folder_issues()
    warnings = _model_root_warnings() + _hub_cache_warnings() + _trash_warnings()
    emit_capped(issues, REPORT_LIMIT)
    emit_capped(warnings, REPORT_LIMIT)
    print(f"[{'FAIL' if issues else 'OK'}] Local state: {len(issues)} issues, {len(warnings)} warning(s)")
    return int(bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
