"""Workbench log evidence: allowlisted recent files and bounded tails."""

import os
from collections.abc import Sequence
from pathlib import Path
from typing import TypedDict

from scripts.config import project_config as project_cfg
from scripts.shared.io.paths import display_path

LOG_ROOTS = (project_cfg.LOGS_DIR, project_cfg.GENERATED_DIR)
EVIDENCE_READ_ROOTS = (project_cfg.TEST_OUTPUT_DIR, project_cfg.BENCHMARK_OUTPUT_DIR)
MAX_LOGS = 80
MAX_TAIL_BYTES = 64 * 1024
MAX_LOG_DEPTH = 4


class LogRow(TypedDict):
    path: str
    area: str
    media: str
    modified: float


def _walk_files(root: Path, depth: int = 0) -> list[Path]:
    if not root.is_dir() or depth > MAX_LOG_DEPTH:
        return []
    found: list[Path] = []
    try:
        entries = sorted(root.iterdir())
    except OSError:
        return []
    for entry in entries:
        try:
            if entry.is_file() and entry.suffix.lower() in {".log", ".jsonl", ".txt", ".json"}:
                found.append(entry)
            elif entry.is_dir():
                found.extend(_walk_files(entry, depth + 1))
        except OSError:
            continue
    return found


def log_rows(*, roots: Sequence[Path] | None = None, base_dir: Path | None = None) -> list[LogRow]:
    """Recent log and generated files inside the allowlisted roots."""
    rows: list[LogRow] = []
    seen: set[Path] = set()
    base = project_cfg.BASE_DIR if base_dir is None else base_dir
    for root in LOG_ROOTS if roots is None else roots:
        for path in _walk_files(root):
            try:
                resolved = path.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                relative = path.relative_to(root)
                area = relative.parts[0].replace("_", "-") if len(relative.parts) > 1 else ""
                rows.append(
                    {"path": display_path(path, base), "area": area, "media": "", "modified": path.stat().st_mtime}
                )
            except OSError:
                continue
    rows.sort(key=lambda row: row["modified"], reverse=True)
    return rows[:MAX_LOGS]


def _allowed_log(relative: str, *, roots: Sequence[Path] | None = None, base_dir: Path | None = None) -> Path:
    base = project_cfg.BASE_DIR if base_dir is None else base_dir
    candidate = Path(relative)
    path = (candidate if candidate.is_absolute() else base / candidate).resolve()
    allowed_roots = LOG_ROOTS if roots is None else roots
    allowed = tuple(root.resolve() for root in allowed_roots)
    if roots is None:
        allowed += tuple(root.resolve() for root in EVIDENCE_READ_ROOTS)
    if not any(path.is_relative_to(root) for root in allowed):
        raise ValueError("log path is outside the allowlisted roots")
    if not path.is_file():
        raise FileNotFoundError(relative)
    return path


def log_tail(
    relative: str, lines: int = 200, *, roots: Sequence[Path] | None = None, base_dir: Path | None = None
) -> str:
    """The last few lines of one allowlisted file, bounded before it is decoded."""
    path = _allowed_log(relative, roots=roots, base_dir=base_dir)
    with path.open("rb") as stream:
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(max(size - MAX_TAIL_BYTES, 0))
        raw = stream.read()
    return "\n".join(raw.decode("utf-8", errors="replace").splitlines()[-max(lines, 1) :])
