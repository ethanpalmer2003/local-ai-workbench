"""Label operations for model_admin: replace, rename and recategorize one catalog entry."""

import time
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.config.models import catalog
from scripts.config.shared.framework_taxonomy import stage_for_category
from scripts.download.models import download_catalog, model_sync
from scripts.shared.io import atomic
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import emit_findings
from scripts.shared.tables import render_table
from scripts.tools.maintenance.model_admin_support import (
    AdminSeams,
    _backup_lookup,
    _excluded,
    _home_lookup,
    _ids_writer,
    _installed_files,
    _mentions,
    _seams,
    move_model_file,
    move_to_trash,
    references,
    replace_reference,
    run_model_sync,
)


def rewrite_files(include_docs: bool, include_tests: bool = False) -> list[Path]:
    files = set(model_sync.source_files())
    if include_tests:
        files.update(project_cfg.TEST_CASES_DIR.rglob("*.py"))
    if include_docs:
        files.update(project_cfg.CONFIG_DIR.rglob("*.md"))
        files.update((project_cfg.BASE_DIR / "notes").rglob("*.md"))
    excluded = {catalog.CATALOG_PATH.resolve(), catalog.IDS_PATH.resolve()}
    return sorted(
        file
        for file in files
        if file.is_file() and not _excluded(file) and file.resolve() not in excluded and "strata" not in file.parts
    )


def _replacement_pairs(old: model_cfg.ModelDownload, new: model_cfg.ModelDownload) -> list[tuple[str, str]]:
    pairs = [(old.label, new.label), (str(old.path), str(new.path))]
    old_name, new_name = catalog.constant_name(old.label), catalog.constant_name(new.label)
    if old_name != new_name:
        pairs.append((old_name, new_name))
    if old.filename and new.filename and old.filename != new.filename:
        pairs.append((old.filename, new.filename))
    if old.path.name != new.path.name:
        pairs.append((old.path.name, new.path.name))
    if old.destination != new.destination:
        pairs.append((old.destination, new.destination))
    return sorted((pair for pair in pairs if pair[0] and pair[0] != pair[1]), key=lambda pair: -len(pair[0]))


def _replace_report(
    old: model_cfg.ModelDownload, new: model_cfg.ModelDownload, *, seams: AdminSeams | None = None
) -> list[str]:
    """Print what changes and return Strata references that block an apply."""
    active = _seams(seams)
    read_refs = references if active.references is None else active.references
    read_mentions = _mentions if active.mentions is None else active.mentions
    refs, _ = read_refs(old)
    found_mentions = read_mentions(old)
    strata = [f"{ref.source}: {ref.path}" for ref in refs if ref.source.startswith("Strata:")]
    strata += [
        f"{display_path(item.path)}:{item.line}: {item.text}" for item in found_mentions if "strata" in item.path.parts
    ]
    print("\n[INFO] Old references:")
    if refs:
        print(render_table([[str(ref.source), str(ref.path)] for ref in refs], ("source", "path")))
    print("\n[INFO] Substitutions:")
    for source, target in _replacement_pairs(old, new):
        print(f"  {source} -> {target}")
    if strata:
        print("\n[FAIL] Strata config references old paths:")
        emit_findings(strata)
    return strata


def _replacement_changes(
    old: model_cfg.ModelDownload,
    new: model_cfg.ModelDownload,
    include_docs: bool,
    include_tests: bool,
    *,
    seams: AdminSeams | None = None,
) -> list[tuple[Path, str]]:
    active = _seams(seams)
    rewrite = rewrite_files if active.rewrite_files is None else active.rewrite_files
    pairs = _replacement_pairs(old, new)
    changed: list[tuple[Path, str]] = []
    for file in rewrite(include_docs, include_tests):
        text = file.read_text(encoding="utf-8-sig", errors="replace")
        updated = text
        for source, target in pairs:
            updated = replace_reference(updated, source, target)
        if updated != text:
            changed.append((file, updated))
    return changed


def print_changes(changed: list[tuple[Path, str]]) -> None:
    print("\n[INFO] Files to update:")
    if changed:
        print(render_table([[display_path(file)] for file, _ in changed], ("file",)))
    if not changed:
        print("  [INFO] (none)")


def _print_dry_run(include_docs: bool, include_tests: bool) -> None:
    print("\n[NEXT] --apply rewrites files, edits catalog, trashes old weights")
    if not include_docs:
        print("[NEXT] --include-docs updates maintained Markdown")
    if not include_tests:
        print("[NEXT] --include-tests updates test fixtures")


def _retire_old(
    old: model_cfg.ModelDownload, new: model_cfg.ModelDownload, stamp: str, *, seams: AdminSeams | None = None
) -> None:
    active = _seams(seams)
    list_files = _installed_files if active.installed_files is None else active.installed_files
    trash = move_to_trash if active.move_to_trash is None else active.move_to_trash
    old_files = list_files(old)
    if old_files:
        for file in old_files:
            trash(file, stamp)
    else:
        print(f"[WARN] No installed file for {old.label} at {display_path(old.path)}; references were changed only.")
    if not new.path.is_file():
        print(
            f"[WARN] {new.label} is not installed at {display_path(new.path)}; references now point at a missing file."
        )


def _planned_changes(
    old: model_cfg.ModelDownload,
    new: model_cfg.ModelDownload,
    apply: bool,
    include_docs: bool,
    include_tests: bool,
    *,
    seams: AdminSeams | None = None,
) -> list[tuple[Path, str]] | None:
    """Report references and plan their rewrites. None when Strata references block an apply."""
    active = _seams(seams)
    strata = _replace_report(old, new, seams=active)
    if strata and apply:
        print("[INFO] Update the native Strata model/mmproj paths manually first; nothing was changed.")
        return None
    changed = _replacement_changes(old, new, include_docs, include_tests, seams=active)
    print_changes(changed)
    return changed


def _write_changed_files(
    label: str, changed: list[tuple[Path, str]], stamp: str, *, seams: AdminSeams | None = None
) -> None:
    active = _seams(seams)
    backup = _backup_lookup(active)
    backup(_home_lookup(active)(label), stamp)
    for file, updated in changed:
        backup(file, stamp)
        atomic.write_text(file, updated)
        print(f"[OK] {display_path(file)}")


def _apply_replacement(
    old: model_cfg.ModelDownload,
    new: model_cfg.ModelDownload,
    changed: list[tuple[Path, str]],
    stamp: str,
    *,
    seams: AdminSeams | None = None,
) -> None:
    active = _seams(seams)
    write_ids = _ids_writer(active)
    _write_changed_files(old.label, changed, stamp, seams=active)
    catalog.remove_entry(old.label, catalog_path=active.catalog_path)
    write_ids()
    _retire_old(old, new, stamp, seams=active)


def command_replace(
    old: model_cfg.ModelDownload,
    new: model_cfg.ModelDownload,
    apply: bool,
    include_docs: bool,
    include_tests: bool = False,
    download: bool = False,
    *,
    seams: AdminSeams | None = None,
) -> int:
    active = _seams(seams)
    print(f"[INFO] Replace {old.label} -> {new.label}")
    changed = _planned_changes(old, new, apply, include_docs, include_tests, seams=active)
    if changed is None:
        return 1
    if not apply:
        if download and not new.path.is_file():
            print(f"\n[INFO] --apply would download {new.label} before rewriting references.")
        _print_dry_run(include_docs, include_tests)
        return 0
    if download and not new.path.is_file():
        download_catalog.download_model(new)
    stamp = str(time.time_ns())
    _apply_replacement(old, new, changed, stamp, seams=active)
    print(f"[OK] Removed {old.label}; kept {new.label}")
    sync = run_model_sync if active.run_model_sync is None else active.run_model_sync
    return sync()


def _label_path(label: str) -> tuple[str, str, str, Path]:
    group = project_cfg.model_group(label)
    label_path = Path(label)
    if label_path.is_absolute() or ".." in label_path.parts:
        raise ValueError(f"Model label must stay inside the data directory: {label}")
    base = project_cfg.component(group).models_dir.relative_to(project_cfg.DATA_DIR)
    try:
        filename = label_path.relative_to(base).as_posix()
    except ValueError as error:
        raise ValueError(f"Model label is outside the {group} models directory: {label}") from error
    destination = project_cfg.model_destination(group, filename)
    if destination != label:
        raise ValueError(f"Model label must equal its data-relative destination: {label} != {destination}")
    target = (project_cfg.DATA_DIR / destination).resolve()
    if not target.is_relative_to(project_cfg.component(group).models_dir.resolve()):
        raise ValueError(f"Model label escapes the {group} models directory: {label}")
    return group, filename, destination, target


def _moved_model(old: model_cfg.ModelDownload, new_label: str, filename: str) -> model_cfg.ModelDownload:
    group, derived, destination, _target = _label_path(new_label)
    if filename != derived:
        raise ValueError(f"Model filename does not match its label path: {filename} != {derived}")
    return model_cfg.ModelDownload(
        group,
        new_label,
        old.url,
        destination,
        old.notes,
        old.sha256,
        old.source_page,
        derived,
        old.category,
        old.speech_class,
        old.cooldown_days,
    )


def _apply_path_change(
    old: model_cfg.ModelDownload,
    new: model_cfg.ModelDownload,
    apply: bool,
    include_docs: bool,
    include_tests: bool,
    *,
    seams: AdminSeams | None = None,
) -> int:
    active = _seams(seams)
    try:
        catalog.validate_entries([catalog.entry_dict(new)])
    except ValueError as error:
        print(f"[FAIL] {error}")
        return 1
    target = new.path.resolve()
    if target != old.path.resolve() and target.exists():
        print(f"[FAIL] target already exists: {display_path(target)}")
        return 1
    changed = _planned_changes(old, new, apply, include_docs, include_tests, seams=active)
    if changed is None:
        return 1
    if not apply:
        print("\n[NEXT] --apply moves the weight, rewrites references and edits the owning catalog")
        return 0
    move = move_model_file if active.move_path is None else active.move_path
    source_exists = old.path.is_file()
    if target != old.path.resolve():
        move(old.path, target)
        if not source_exists:
            print(f"[WARN] No installed file at {display_path(old.path)}; references and catalog path changed only.")
    _write_changed_files(old.label, changed, str(time.time_ns()), seams=active)
    catalog.set_entry_path(old.label, new.label, new.filename or "", catalog_path=active.catalog_path)
    _ids_writer(active)()
    print(f"[OK] Moved {old.label} -> {new.label}; weight at {display_path(target)}")
    sync = run_model_sync if active.run_model_sync is None else active.run_model_sync
    return sync()


def command_rename(
    old: model_cfg.ModelDownload,
    new_label: str,
    apply: bool,
    include_docs: bool,
    include_tests: bool = False,
    *,
    seams: AdminSeams | None = None,
) -> int:
    """A path rename: the label is the data-relative destination and the weight moves with it."""
    active = _seams(seams)
    if any(model.label == new_label for model in catalog.load_catalog(active.catalog_path)):
        print(f"[FAIL] label already exists: {new_label}")
        return 1
    try:
        _group, filename, _destination, _target = _label_path(new_label)
        new = _moved_model(old, new_label, filename)
    except ValueError as error:
        print(f"[FAIL] {error}")
        return 1
    print(f"[INFO] Rename {old.label} -> {new.label}")
    return _apply_path_change(old, new, apply, include_docs, include_tests, seams=active)


def command_relocate(
    model: model_cfg.ModelDownload, filename: str, apply: bool, *, seams: AdminSeams | None = None
) -> int:
    """Change one entry's filename and move its weight; the path-derived label follows."""
    active = _seams(seams)
    if not filename or Path(filename).is_absolute() or ".." in Path(filename).parts:
        print(f"[FAIL] filename must stay inside the models directory: {filename!r}")
        return 1
    destination = project_cfg.model_destination(model.group, filename)
    new_label = destination
    others = catalog.load_catalog(active.catalog_path)
    if any(
        other.label != model.label and (other.label == new_label or other.destination == destination)
        for other in others
    ):
        print(f"[FAIL] destination already used by another entry: {destination}")
        return 1
    try:
        new = _moved_model(model, new_label, filename)
    except ValueError as error:
        print(f"[FAIL] {error}")
        return 1
    print(f"[INFO] Relocate {model.label}: {model.filename} -> {filename}")
    print(f"[INFO] Path: {display_path(model.path)} -> {display_path(new.path)}")
    return _apply_path_change(model, new, apply, False, False, seams=active)


def command_promote(model: model_cfg.ModelDownload, apply: bool, *, seams: AdminSeams | None = None) -> int:
    """Move one overlay entry into the tracked catalog. The weight file stays where it is."""
    active = _seams(seams)
    overlay = catalog.overlay_path()
    overlay_entries = catalog.load_entries(overlay) if overlay.is_file() else []
    entry = next((item for item in overlay_entries if str(item.get("label")) == model.label), None)
    if entry is None:
        print(f"[FAIL] not in the local overlay: {model.label}")
        return 1
    catalog_path = active.catalog_path or catalog.CATALOG_PATH
    if any(str(item.get("label")) == model.label for item in catalog.load_entries(catalog_path)):
        print(f"[FAIL] already in the tracked catalog: {model.label}")
        return 1
    print(f"[INFO] Promote {model.label} from overlay to catalog")
    if not apply:
        print("\n[NEXT] --apply moves the entry and regenerates ids; the weight stays put")
        return 0
    backup = _backup_lookup(active)
    stamp = str(time.time_ns())
    backup(overlay, stamp)
    backup(catalog_path, stamp)
    catalog.save_catalog([item for item in overlay_entries if item is not entry], overlay)
    tracked = catalog.load_entries(catalog_path)
    catalog.save_catalog([*tracked, entry], catalog_path)
    _ids_writer(active)()
    print(f"[OK] Promoted {model.label}; weight unchanged at {display_path(model.path)}")
    sync = run_model_sync if active.run_model_sync is None else active.run_model_sync
    return sync()


def command_recategorize(
    model: model_cfg.ModelDownload, category: str, apply: bool, *, seams: AdminSeams | None = None
) -> int:
    """One entry's category change: label, destination and weights stay put."""
    active = _seams(seams)
    expected_root = stage_for_category(category)
    if expected_root is None or model.destination.split("/", 1)[0] != expected_root:
        print(
            f"[FAIL] {category} belongs under the {expected_root}/ stage root; "
            f"{model.label} stays in {model.destination.split('/', 1)[0]}/"
        )
        return 1
    print(f"[INFO] Recategorize {model.label}: {model.category or '(none)'} -> {category}")
    if not apply:
        print("\n[NEXT] --apply edits the owning catalog and regenerates ids; weights stay put")
        return 0
    _backup_lookup(active)(_home_lookup(active)(model.label), str(time.time_ns()))
    catalog.set_entry_category(model.label, category, catalog_path=active.catalog_path)
    _ids_writer(active)()
    print(f"[OK] {model.label} is now category {category}; weight unchanged at {display_path(model.path)}")
    sync = run_model_sync if active.run_model_sync is None else active.run_model_sync
    return sync()
