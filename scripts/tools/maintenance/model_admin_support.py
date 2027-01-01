"""Seams, model references and filesystem helpers shared by the model admin."""

import json
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.config.models import catalog
from scripts.config.trash import trash_dir
from scripts.download.models import model_sync, updates
from scripts.shared.io.paths import display_path
from scripts.shared.tables import render_grouped_table, render_table
from scripts.tools.maintenance.profile_retirement import ProfileRetirement

__all__ = [
    "AdminSeams",
    "Mention",
    "_backup_file",
    "_backup_lookup",
    "_blocker_lines",
    "_entry_json",
    "_excluded",
    "_home_lookup",
    "_ids_writer",
    "_installed_files",
    "_mention_files",
    "_mention_needles",
    "_mentions",
    "_model_for",
    "_path_matches",
    "_print_retirement",
    "_seams",
    "_trash_target",
    "contains_reference",
    "move_model_file",
    "move_to_trash",
    "references",
    "replace_reference",
]


_REFERENCE_NEIGHBORS = r"A-Za-z0-9_.\-"


@lru_cache(maxsize=512)
def reference_pattern(needle: str) -> re.Pattern[str]:
    """Match a model label, path, filename or constant without touching a longer neighbouring name."""
    return re.compile(rf"(?<![{_REFERENCE_NEIGHBORS}]){re.escape(needle)}(?![{_REFERENCE_NEIGHBORS}])")


def contains_reference(text: str, needles: Iterable[str]) -> bool:
    return any(needle and reference_pattern(needle).search(text) for needle in needles)


def replace_reference(text: str, source: str, target: str) -> str:
    if not source:
        return text
    return reference_pattern(source).sub(lambda _match: target, text)


def move_model_file(source: Path, target: Path) -> None:
    if source.is_file() and target.resolve() != source.resolve():
        target.parent.mkdir(parents=True, exist_ok=True)
        source.rename(target)


@dataclass(frozen=True)
class Mention:
    path: Path
    line: int
    text: str


def run_model_sync(*, seams: "AdminSeams | None" = None) -> int:
    """unreferenced personal files are warnings, not a failed removal."""
    active = _seams(seams)
    runner = subprocess.run if active.subprocess_run is None else active.subprocess_run
    result = runner(
        [sys.executable, "-m", "scripts.download.models.model_sync"],
        cwd=project_cfg.BASE_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    print(result.stdout.strip())
    if result.stderr.strip():
        print(result.stderr.strip(), file=sys.stderr)
    if result.returncode and "[FAIL]" not in (result.stdout + result.stderr):
        print("[WARN] model sync reported warnings only; the change is complete", file=sys.stderr)
        return 0
    return result.returncode


def normalize_catalog(apply: bool, *, seams: "AdminSeams | None" = None) -> int:
    """Strip stored group fields from catalog files. Group is derived from the label."""
    active = _seams(seams)
    paths = [active.catalog_path or catalog.CATALOG_PATH]
    if active.catalog_path is None:
        overlay = catalog.overlay_path()
        if overlay.is_file() and overlay not in paths:
            paths.append(overlay)
    load = active.load_entries or (lambda path: catalog.load_entries(path))
    save = active.save_catalog or (lambda entries, path: catalog.save_catalog(entries, path))
    backup = _backup_lookup(active)
    stamp = str(time.time_ns())
    changed = False
    for path in paths:
        entries = load(path)
        cleaned = [{key: value for key, value in entry.items() if key != "group"} for entry in entries]
        removed = sum("group" in entry for entry in entries)
        if not removed:
            print(f"[OK] {display_path(path)} already has no group fields")
            continue
        catalog.validate_entries(cleaned)
        print(f"[INFO] {display_path(path)}: remove group from {removed} entry(s)")
        changed = True
        if apply:
            backup(path, stamp)
            save(cleaned, path)
            print(f"[OK] {display_path(path)}")
    if not apply:
        if changed:
            print("\n[NEXT] --apply rewrites the catalog files and regenerates ids")
        return 0
    if not changed:
        return 0
    _ids_writer(active)()
    sync = run_model_sync if active.run_model_sync is None else active.run_model_sync
    return sync()


def _seams(seams: "AdminSeams | None") -> "AdminSeams":
    return AdminSeams() if seams is None else seams


def _backup_lookup(active: "AdminSeams") -> Callable[[Path, str], Path | None]:
    return _backup_file if active.backup_file is None else active.backup_file


def _home_lookup(active: "AdminSeams") -> Callable[[str], Path]:
    if active.entry_home is not None:
        return active.entry_home
    return lambda label: catalog.entry_home(label, catalog_path=active.catalog_path)


def _ids_writer(active: "AdminSeams") -> Callable[[], None]:
    if active.write_ids is not None:
        return active.write_ids
    return lambda: catalog.write_ids(path=active.ids_path)


@dataclass(frozen=True)
class AdminSeams:
    references: Callable[[model_cfg.ModelDownload], tuple[list[model_sync.ModelReference], list[str]]] | None = None
    mentions: Callable[[model_cfg.ModelDownload], list[Mention]] | None = None
    installed_files: Callable[[model_cfg.ModelDownload], list[Path]] | None = None
    rewrite_files: Callable[[bool, bool], list[Path]] | None = None
    backup_file: Callable[[Path, str], Path | None] | None = None
    move_to_trash: Callable[[Path, str], None] | None = None
    move_path: Callable[[Path, Path], None] | None = None
    find_evidence_runs: Callable[[set[str], set[str]], list[Path]] | None = None
    run_model_sync: Callable[[], int] | None = None
    command_replace: Callable[..., int] | None = None
    subprocess_run: Callable[..., subprocess.CompletedProcess[str]] | None = None
    catalog_path: Path | None = None
    ids_path: Path | None = None
    entry_home: Callable[[str], Path] | None = None
    load_entries: Callable[[Path | None], list[dict[str, Any]]] | None = None
    save_catalog: Callable[[list[dict[str, Any]], Path | None], None] | None = None
    write_ids: Callable[[], None] | None = None
    upsert_entry: Callable[[dict[str, Any]], Path] | None = None
    models: tuple[model_cfg.ModelDownload, ...] | None = None
    retired_profiles_path: Path | None = None
    data_dir: Path | None = None
    hub_factory: Callable[[], updates.Hub] | None = None
    hub_digest: Callable[[model_cfg.ModelDownload, updates.Hub], str | None] | None = None


def _model_for(value: str) -> model_cfg.ModelDownload:
    """One catalog entry by label, installed path, bare filename or unique stem fragment."""
    path = Path(value)
    models = list(catalog.load_catalog())
    for model in models:
        if model.label == value or model.path == path or model.path.name == value:
            return model
    fragment = value.lower()
    matches = [model for model in models if fragment in model.label.lower() or fragment in model.path.name.lower()]
    if len(matches) == 1:
        return matches[0]
    if matches:
        names = ", ".join(model.label for model in matches)
        raise SystemExit(f"[FAIL] Ambiguous model fragment {value!r}; matches: {names}")
    raise SystemExit(f"[FAIL] Unknown catalog label or path: {value}")


def _path_matches(candidate: Path, model_path: Path) -> bool:
    candidate, target = candidate.resolve(), model_path.resolve()
    if candidate == target:
        return True
    marker = "-00001-of-"
    if marker in target.name:
        prefix = target.name.split(marker, 1)[0]
        return candidate.parent == target.parent and candidate.name.startswith(prefix + "-")
    return False


def references(model: model_cfg.ModelDownload) -> tuple[list[model_sync.ModelReference], list[str]]:
    warnings: list[str] = []
    found = [
        ref
        for ref in (*model_sync.runtime_references(), *model_sync.catalog_references())
        if _path_matches(ref.path, model.path)
    ]
    try:
        found.extend(ref for ref in model_sync.strata_references() if _path_matches(ref.path, model.path))
    except (OSError, ValueError, KeyError) as error:
        warnings.append(f"Strata references unavailable: {error}")
    return found, warnings


def _excluded(path: Path) -> bool:
    return bool({"output", "old", "retired", "__pycache__"} & set(path.parts))


def _mention_files() -> list[Path]:
    files = set(model_sync.source_files())
    files.update(project_cfg.TEST_CASES_DIR.rglob("*.py"))
    files.update(project_cfg.CONFIG_DIR.rglob("*.md"))
    files.update((project_cfg.BASE_DIR / "notes").rglob("*.md"))
    files.add(project_cfg.BASE_DIR / "README.md")
    return sorted(file for file in files if file.is_file() and not _excluded(file))


def _mention_needles(model: model_cfg.ModelDownload) -> set[str]:
    """Every spelling a reference can take: label, enum member, filename, destination and stem."""
    needles = {model.label, model.path.name, model.destination, model.path.stem}
    needles.add(catalog.constant_name(model.label))
    return {needle for needle in needles if needle}


def _mentions(model: model_cfg.ModelDownload) -> list[Mention]:
    needles = _mention_needles(model)
    found: list[Mention] = []
    for file in _mention_files():
        try:
            lines = file.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError:
            continue
        for number, line in enumerate(lines, 1):
            if contains_reference(line, needles):
                found.append(Mention(file, number, line.strip()))
    return found


def _blocker_lines(
    model: model_cfg.ModelDownload, refs: list[model_sync.ModelReference], found_mentions: list[Mention]
) -> list[str]:
    catalog_dir = catalog.CATALOG_PATH.parent
    blockers = [
        f"{ref.source}: {ref.path}" for ref in refs if ref.required and not ref.source.startswith("download catalog:")
    ]
    blockers += [
        f"{display_path(item.path)}:{item.line}: {item.text}"
        for item in found_mentions
        if catalog_dir not in item.path.parents
    ]
    return blockers


def _print_retirement(model: model_cfg.ModelDownload, retirement: ProfileRetirement, docs: list[Mention]) -> None:
    print("[INFO] Retire profiles:")
    if not retirement.names:
        print(f"  [INFO] (no LLAMACPP_PROFILES entry uses {model.label})")
        return
    groups = [
        ("profiles", [[name, "retired/profiles.py"] for name in retirement.names]),
        ("assignments", [[name, "retired/profiles.py"] for name in retirement.removed]),
        ("ini files", [[ini, "retired/"] for ini in retirement.inis]),
    ]
    present = [(title, rows) for title, rows in groups if rows]
    if present:
        print(render_grouped_table(present, ("item", "destination")))
    warnings = [["leftover", line] for line in retirement.leftovers] + [
        ["doc mention", f"{display_path(item.path)}:{item.line}"] for item in docs
    ]
    if warnings:
        print(render_table(warnings, ("kind", "detail")))


def _entry_json(model: model_cfg.ModelDownload) -> str:
    return json.dumps(catalog.entry_dict(model), indent=2)


def _installed_files(model: model_cfg.ModelDownload) -> list[Path]:
    """First shard may already be gone. Still collect any surviving shards."""
    target = model.path
    marker = "-00001-of-"
    if marker not in target.name:
        return [target] if target.is_file() else []
    prefix, _, split = target.name.partition(marker)
    try:
        count = int(split.split(".", 1)[0])
    except ValueError:
        return [target] if target.is_file() else []
    expected = [
        target.with_name(f"{prefix}-{index:05d}-of-{split.split('.', 1)[0]}.gguf") for index in range(1, count + 1)
    ]
    found = [path for path in expected if path.is_file()]
    if found:
        return found
    return sorted(target.parent.glob(f"{prefix}-*-of-*.gguf")) if target.parent.is_dir() else []


def _trash_target(source: Path, stamp: str) -> Path:
    try:
        relative = source.resolve().relative_to(project_cfg.BASE_DIR)
    except ValueError:
        relative = Path(source.name)
    return trash_dir() / "model_admin" / stamp / relative


def _backup_file(source: Path, stamp: str) -> Path | None:
    if not source.is_file():
        return None
    target = _trash_target(source, stamp)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    print(f"[BACKUP] {source} -> {target}")
    return target


def move_to_trash(source: Path, stamp: str) -> None:
    target = _trash_target(source, stamp)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))
    print(f"[OK] {source} -> {target}")
