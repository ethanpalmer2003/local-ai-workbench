"""Inspect, locate, add, rename, recategorize, replace and safely retire model-catalog weights."""

import argparse
import json
import time
from pathlib import Path

import huggingface_hub

from scripts.config import project_config as project_cfg
from scripts.config.llamacpp.profiles import LLAMACPP_PROFILES
from scripts.config.models import api as model_cfg
from scripts.config.models import catalog
from scripts.download.models import download_catalog, model_sync, updates
from scripts.download.models import download_catalog as download
from scripts.shared.cli import add_subcommands
from scripts.shared.io import atomic
from scripts.shared.io.lines import count_matching, remove_matching_lines
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import emit_capped, emit_findings
from scripts.shared.staleness import content_digest
from scripts.shared.tables import render_table
from scripts.tools.maintenance.model_admin_support import (
    AdminSeams,
    _backup_file,
    _backup_lookup,
    _blocker_lines,
    _entry_json,
    _excluded,
    _home_lookup,
    _ids_writer,
    _installed_files,
    _mentions,
    _model_for,
    _path_matches,
    _print_retirement,
    _seams,
    _trash_target,
    move_to_trash,
    normalize_catalog,
    references,
    run_model_sync,
)
from scripts.tools.maintenance.model_evidence import (
    REMOVED_SEGMENT,
    command_evidence,
    find_evidence_runs,
    model_needles,
    move_evidence_runs,
    other_catalog_needles,
    print_evidence,
)
from scripts.tools.maintenance.profile_retirement import (
    PROFILES_PATH,
    RETIRED_PROFILES_HEADER,
    RETIRED_PROFILES_PATH,
    ProfileRetirement,
    move_retired_inis,
    retired_append,
    retirement_plan,
)

__all__ = ["_path_matches"]


def _print_model(model: model_cfg.ModelDownload) -> None:
    refs, warnings = references(model)
    found_mentions = _mentions(model)
    print(f"[INFO] Label    : {model.label}")
    print(f"[INFO] Group    : {model.group}")
    print(f"[INFO] Path     : {model.path} ({'installed' if model.path.is_file() else 'missing'})")
    print(f"[INFO] Category : {model.category}")
    print("\n[INFO] References:")
    if refs:
        print(
            render_table(
                [["REQUIRED" if ref.required else "catalog", str(ref.source), str(ref.path)] for ref in refs],
                ("level", "source", "path"),
            )
        )
    if found_mentions:
        print("\n[INFO] Source mentions:")
        mentions = [f"{display_path(item.path)}:{item.line}: {item.text}" for item in found_mentions]
        emit_capped(mentions, 80)
    blockers = _blocker_lines(model, refs, found_mentions)
    if blockers:
        print("\n[INFO] Blocking references (remove/replace these first):")
        emit_capped(blockers, 80)
    emit_findings(warnings)
    print(f"\n[INFO] Catalog source: {catalog.CATALOG_PATH.relative_to(project_cfg.BASE_DIR)}")
    print("Catalog entry:\n" + _entry_json(model))


def _command_status(model: model_cfg.ModelDownload) -> int:
    _print_model(model)
    return 0


def _mentions_needle(text: str, needles: set[str]) -> bool:
    return any(needle and needle in text for needle in needles)


def _line_is_only_reference(text: str, needles: set[str]) -> bool:
    """True when a line is just a quoted label/path, so deleting it cannot strand syntax."""
    stripped = text.strip().rstrip(",").strip()
    if stripped.startswith(('"', "'")) and stripped.endswith(('"', "'")):
        stripped = stripped[1:-1]
    return stripped in needles


def _prune_metadata_reference(path: Path, label: str) -> tuple[str, list[str]]:
    """Drop one model label from a metadata JSON entry, removing the entry only when it empties."""
    original = path.read_text(encoding="utf-8-sig", errors="replace")
    try:
        payload = json.loads(original)
    except json.JSONDecodeError as error:
        return original, [f"{display_path(path)}:{error.lineno}: invalid JSON: {error.msg}"]
    except ValueError as error:
        return original, [f"{display_path(path)}: invalid JSON: {error}"]
    if not isinstance(payload, dict):
        return original, [f"{display_path(path)}: expected a JSON object"]
    key = "models" if path.name == "model_languages.json" else "results"
    rows = payload.get(key)
    if not isinstance(rows, list):
        return original, [f"{display_path(path)}: expected a {key} list"]
    kept = []
    changed = False
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("model_ids"), list) and label in row["model_ids"]:
            changed = True
            remaining = [item for item in row["model_ids"] if item != label]
            if not remaining:
                continue
            row["model_ids"] = remaining
        kept.append(row)
    if not changed:
        return original, []
    payload[key] = kept
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n", []


def _strip_references(
    model: model_cfg.ModelDownload,
    include_docs: bool,
    include_tests: bool,
    expected_removed: dict[Path, int] | None = None,
    *,
    seams: AdminSeams | None = None,
) -> tuple[list[tuple[Path, str]], list[str]]:
    """Delete standalone reference lines and return the rest for a human to decide.

    Metadata JSON rows that become empty lose the whole row. `expected_removed` counts the standalone
    lines an earlier scan found per file. A file whose count moved since that scan is left rewritten by
    nobody and reported as a blocker, never silently kept.
    """
    active = _seams(seams)
    needles = {model.label, model.path.name, model.destination}
    rewrite = _rewrite_files if active.rewrite_files is None else active.rewrite_files
    catalog_path = catalog.CATALOG_PATH if active.catalog_path is None else active.catalog_path

    def standalone(line: str) -> bool:
        return _mentions_needle(line, needles) and _line_is_only_reference(line, needles)

    changed: list[tuple[Path, str]] = []
    leftovers: list[str] = []
    for file in rewrite(include_docs, include_tests):
        text = file.read_text(encoding="utf-8-sig", errors="replace")
        if file.parent == catalog_path.parent and file.name in {"model_languages.json", "model_quality.json"}:
            updated, problems = _prune_metadata_reference(file, model.label)
            leftovers.extend(problems)
            if updated != text:
                changed.append((file, updated))
            continue
        lines = text.splitlines(keepends=True)
        expected = expected_removed.get(file, 0) if expected_removed is not None else count_matching(lines, standalone)
        try:
            kept, removed = remove_matching_lines(
                lines, standalone, expected_removed=expected, label=display_path(file)
            )
        except ValueError as error:
            leftovers.append(str(error))
            continue
        for number, line in enumerate(lines, 1):
            if _mentions_needle(line, needles) and not _line_is_only_reference(line, needles):
                leftovers.append(f"{display_path(file)}:{number}: {line.strip()}")
        if removed:
            changed.append((file, "".join(kept)))
    return changed, leftovers


def _removal_plan(
    model: model_cfg.ModelDownload,
    strip: bool,
    include_docs: bool,
    include_tests: bool,
    retirement: ProfileRetirement | None = None,
    *,
    seams: AdminSeams | None = None,
) -> tuple[list[str], list[tuple[Path, str]], list[Path]]:
    """the profile references this move handles are not blockers, and neither are the.

    mentions on the lines the retirement itself
    removes from the profiles file.
    """
    active = _seams(seams)
    read_refs = references if active.references is None else active.references
    read_mentions = _mentions if active.mentions is None else active.mentions
    list_files = _installed_files if active.installed_files is None else active.installed_files
    rewrite = _rewrite_files if active.rewrite_files is None else active.rewrite_files
    refs, _ = read_refs(model)
    found = read_mentions(model)
    blockers = _blocker_lines(model, refs, found)
    changed: list[tuple[Path, str]] = []
    if strip:
        needles = {model.label, model.path.name, model.destination}
        rewrites = set(rewrite(include_docs, include_tests))
        expected: dict[Path, int] = {}
        for item in found:
            if item.path in rewrites and _line_is_only_reference(item.text, needles):
                expected[item.path] = expected.get(item.path, 0) + 1
        changed, leftovers = _strip_references(model, include_docs, include_tests, expected, seams=active)
        blockers = [*blockers, *leftovers]
    if retirement is not None:
        prefixes = ("LLAMACPP_PROFILES[", f"{display_path(PROFILES_PATH)}:", f"{PROFILES_PATH}:")
        blockers = [line for line in blockers if not line.startswith(prefixes)]
        if retirement.names:
            changed.append((PROFILES_PATH, retirement.updated_text))
    return blockers, changed, list_files(model)


def _apply_removal(
    model: model_cfg.ModelDownload,
    changed: list[tuple[Path, str]],
    files: list[Path],
    stamp: str,
    retirement: ProfileRetirement | None = None,
    *,
    seams: AdminSeams | None = None,
) -> None:
    active = _seams(seams)
    backup = _backup_lookup(active)
    trash = move_to_trash if active.move_to_trash is None else active.move_to_trash
    find_home = _home_lookup(active)
    write_ids = _ids_writer(active)
    for file, updated in changed:
        backup(file, stamp)
        atomic.write_text(file, updated)
        print(f"[OK] {display_path(file)}")
    if retirement is not None and retirement.names:
        retired_path = RETIRED_PROFILES_PATH if active.retired_profiles_path is None else active.retired_profiles_path
        backup(retired_path, stamp)
        existing = retired_path.read_text(encoding="utf-8") if retired_path.is_file() else ""
        if not existing:
            existing = RETIRED_PROFILES_HEADER
        atomic.write_text(retired_path, existing + retired_append(retirement))
        print(f"[OK] {display_path(retired_path)}")
        move_retired_inis(retirement)
    home = find_home(model.label)
    backup(home, stamp)
    removed = catalog.remove_entry(model.label, catalog_path=active.catalog_path)
    if removed is None:
        print(
            f"[WARN] {model.label} is not listed in {display_path(active.catalog_path or catalog.CATALOG_PATH)}; "
            "the weights were still retired."
        )
    else:
        write_ids()
        print(f"[OK] Removed {model.label} from {display_path(removed)}")
    for file in files:
        trash(file, stamp)


def _plan_retirement(
    model: model_cfg.ModelDownload, retire_profiles: bool, *, seams: AdminSeams | None = None
) -> ProfileRetirement | None:
    """The profile retirement a delete-only removal asked for, printed before the plan."""
    if not retire_profiles:
        return None
    active = _seams(seams)
    read_mentions = _mentions if active.mentions is None else active.mentions
    retirement = retirement_plan(model, PROFILES_PATH.read_text(encoding="utf-8"), LLAMACPP_PROFILES)
    docs = [item for item in read_mentions(model) if item.path.suffix == ".md"]
    _print_retirement(model, retirement, docs)
    return retirement


def _planned_evidence(model: model_cfg.ModelDownload, *, seams: AdminSeams | None = None) -> list[Path]:
    """Evidence runs the removal will move, previewed in the plan."""
    active = _seams(seams)
    finder = find_evidence_runs if active.find_evidence_runs is None else active.find_evidence_runs
    runs = finder(model_needles(model), other_catalog_needles(model.label))
    print_evidence(runs)
    return runs


def _apply_evidence(runs: list[Path]) -> None:
    if runs:
        print(f"[INFO] Moving {len(runs)} evidence run(s) under {REMOVED_SEGMENT}/:")
        move_evidence_runs(runs)


def _command_remove(
    model: model_cfg.ModelDownload,
    apply: bool,
    to: str | None = None,
    strip: bool = False,
    include_docs: bool = False,
    include_tests: bool = False,
    download: bool = False,
    force: bool = False,
    retire_profiles: bool = False,
    *,
    seams: AdminSeams | None = None,
) -> int:
    active = _seams(seams)
    if to is not None:
        new = _model_for(to)
        if new.label == model.label:
            print(f"[FAIL] replacement equals old model ({model.label})")
            return 1
        replace = command_replace if active.command_replace is None else active.command_replace
        return replace(model, new, apply, include_docs, include_tests, download)
    retirement = _plan_retirement(model, retire_profiles, seams=active)
    blockers, changed, files = _removal_plan(model, strip, include_docs, include_tests, retirement, seams=active)
    evidence_runs = _planned_evidence(model, seams=active)
    if strip:
        _print_changes(changed)
    print(f"[INFO] Remove {model.label}")
    if files:
        print(render_table([[_trash_target(file, "<run>")] for file in files], ("move",)))
    if not files:
        print("  [WARN] No installed file; cleaning the catalog/references only.")
    if blockers and not force:
        print("\n[FAIL] Refusing removal; still referenced:")
        emit_capped(blockers, 80)
        if not strip:
            print("\n[NEXT] --to NEW replaces references; --delete-only --strip-references for standalone lines")
        return 1
    if not apply:
        print("\n[NEXT] --apply edits catalog, moves files to trash")
        return 0
    _apply_removal(model, changed, files, str(time.time_ns()), retirement, seams=active)
    _apply_evidence(evidence_runs)
    sync = run_model_sync if active.run_model_sync is None else active.run_model_sync
    return sync()


def _rewrite_files(include_docs: bool, include_tests: bool = False) -> list[Path]:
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
    rewrite = _rewrite_files if active.rewrite_files is None else active.rewrite_files
    pairs = _replacement_pairs(old, new)
    changed: list[tuple[Path, str]] = []
    for file in rewrite(include_docs, include_tests):
        text = file.read_text(encoding="utf-8-sig", errors="replace")
        updated = text
        for source, target in pairs:
            updated = updated.replace(source, target)
        if updated != text:
            changed.append((file, updated))
    return changed


def _print_changes(changed: list[tuple[Path, str]]) -> None:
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
    _print_changes(changed)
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


def command_rename(
    old: model_cfg.ModelDownload,
    new_label: str,
    apply: bool,
    include_docs: bool,
    include_tests: bool = False,
    *,
    seams: AdminSeams | None = None,
) -> int:
    """A label rename: references follow the new label, the weight file never moves."""
    active = _seams(seams)
    if any(model.label == new_label for model in catalog.load_catalog(active.catalog_path)):
        print(f"[FAIL] label already exists: {new_label}")
        return 1
    try:
        group = project_cfg.model_group(new_label)
    except ValueError as error:
        print(f"[FAIL] {error}")
        return 1
    destination = project_cfg.model_destination(group, old.filename) if old.filename else old.destination
    target = (project_cfg.DATA_DIR / destination).resolve()
    if not target.is_relative_to(project_cfg.component(group).models_dir.resolve()):
        print(f"[FAIL] {destination} is outside the {group} models directory; nothing was changed.")
        return 1
    new = model_cfg.ModelDownload(
        group,
        new_label,
        old.url,
        destination,
        old.notes,
        old.sha256,
        old.source_page,
        old.filename,
        old.category,
        old.speech_class,
        old.cooldown_days,
    )
    print(f"[INFO] Rename {old.label} -> {new.label}")
    changed = _planned_changes(old, new, apply, include_docs, include_tests, seams=active)
    if changed is None:
        return 1
    if not apply:
        print("\n[NEXT] --apply rewrites references, renames the catalog label and regenerates ids; weights stay put")
        return 0
    _write_changed_files(old.label, changed, str(time.time_ns()), seams=active)
    catalog.rename_entry(old.label, new_label, catalog_path=active.catalog_path)
    _ids_writer(active)()
    print(f"[OK] Renamed {old.label} -> {new.label}; weight unchanged at {display_path(new.path)}")
    sync = run_model_sync if active.run_model_sync is None else active.run_model_sync
    return sync()


def command_recategorize(
    model: model_cfg.ModelDownload, category: str, apply: bool, *, seams: AdminSeams | None = None
) -> int:
    """One entry's category change: label, destination and weights stay put."""
    active = _seams(seams)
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


def _command_add(args: argparse.Namespace) -> int:
    entry = {
        "category": args.category,
        "label": args.label,
        "filename": args.filename,
        "url": args.url,
        "notes": args.notes,
        "sha256": args.sha256,
        "source_page": args.source_page,
    }
    target = catalog.overlay_path() if args.overlay else catalog.CATALOG_PATH
    if not target.is_file():
        print(f"[FAIL] Catalog file does not exist: {target}")
        return 1
    entries = [*catalog.load_entries(target), entry]
    try:
        catalog.validate_entries(entries)
    except ValueError as error:
        print(f"[FAIL] {display_path(target)}: {error}")
        return 1
    print(json.dumps(entry, indent=2))
    if not args.apply:
        print(f"\n[NEXT] --apply appends this entry to {display_path(target)}")
        return 0
    stamp = str(time.time_ns())
    _backup_file(target, stamp)
    catalog.upsert_entry(entry, target)
    if target == catalog.CATALOG_PATH:
        catalog.write_ids()
    print(f"[OK] Added {args.label} to {display_path(target)}")
    if args.download:
        download.download_model(catalog.get(args.label))
    return run_model_sync()


def _dispatch_remove(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.to is None and not args.delete_only:
        parser.error("choose --to NEW for replacement, or --delete-only for removal")
    if (args.retire_profiles or args.purge) and args.to is not None:
        parser.error("--retire-profiles/--purge needs --delete-only; a replacement rewrites the profiles")
    return _command_remove(
        _model_for(args.label),
        args.apply,
        to=args.to,
        strip=args.strip_references or args.purge,
        include_docs=args.include_docs or args.purge,
        include_tests=args.include_tests or args.purge,
        download=args.download,
        force=args.force,
        retire_profiles=args.retire_profiles or args.purge,
    )


def _command_link_language(label: str, distribution: str, apply: bool) -> int:
    """Link one catalog model to an existing language-coverage distribution."""
    model = _model_for(label)
    path = project_cfg.MODELS_CONFIG_DIR / "model_languages.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    entries = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        print(f"[FAIL] Expected a models list in {display_path(path)}")
        return 1
    target = next(
        (entry for entry in entries if isinstance(entry, dict) and entry.get("distribution") == distribution), None
    )
    if target is None:
        print(f"[FAIL] Unknown language distribution {distribution} in {display_path(path)}")
        return 1
    model_ids = target.get("model_ids")
    if not isinstance(model_ids, list):
        print(f"[FAIL] {distribution} in {display_path(path)} has no model_ids list")
        return 1
    if model.label in model_ids:
        print(f"[OK] {model.label} is already listed under {distribution}")
        return 0
    model_ids.append(model.label)
    print(f"[INFO] Link {model.label} to language distribution {distribution}")
    if not apply:
        print("\n[NEXT] --apply edits model_languages.json")
        return 0
    _backup_file(path, str(time.time_ns()))
    atomic.write_text(path, json.dumps(payload, indent=2) + "\n")
    print(f"[OK] {display_path(path)}")
    return 0


def _digest_state(
    model: model_cfg.ModelDownload, api: updates.Hub, *, seams: AdminSeams | None = None
) -> tuple[str, str | None]:
    """What the audit can say about one installed entry, and the digest when it may be recorded."""
    active = _seams(seams)
    path = model.path if active.data_dir is None else model.path_in(active.data_dir)
    if model.sha256 or not path.is_file():
        return "", None
    digest_fn = updates.upstream_digest if active.hub_digest is None else active.hub_digest
    digest = digest_fn(model, api)
    if digest is None:
        return "no upstream digest", None
    if content_digest(path) != digest:
        return "MISMATCH", None
    return "record", digest


def _apply_digests(recorded: dict[str, str], *, seams: AdminSeams | None = None) -> None:
    """Write the digests into the file that lists each entry, in place, so the catalog keeps its order."""
    active = _seams(seams)
    backup = _backup_lookup(active)
    find_home = _home_lookup(active)
    load_entries = catalog.load_entries if active.load_entries is None else active.load_entries
    save_catalog = catalog.save_catalog if active.save_catalog is None else active.save_catalog
    write_ids = _ids_writer(active)
    homes = {find_home(label) for label in recorded}
    stamp = str(time.time_ns())
    for home in homes:
        backup(home, stamp)
    for home in sorted(homes):
        entries = load_entries(home)
        for entry in entries:
            if str(entry.get("label")) in recorded:
                entry["sha256"] = recorded[str(entry["label"])]
        save_catalog(entries, home)
    write_ids()
    print(f"[OK] recorded {len(recorded)} digest(s)")


def _command_digests(apply: bool, *, seams: AdminSeams | None = None) -> int:
    """Record a missing sha256 from the Hub's LFS oid, after the installed file proves equal.

    The Hub publishes the digest at the pinned revision. The installed copy is hashed first, so a file
    that drifted is reported instead of being given a digest it does not have.
    """
    active = _seams(seams)
    factory = (
        (lambda: huggingface_hub.HfApi(token=project_cfg.HF_TOKEN))
        if active.hub_factory is None
        else active.hub_factory
    )
    api = factory()
    models = model_cfg.MODELS if active.models is None else active.models
    rows: list[tuple[str, str, str]] = []
    recorded: dict[str, str] = {}
    mismatched = 0
    for model in models:
        state, digest = _digest_state(model, api, seams=active)
        if not state:
            continue
        rows.append((model.label, state, digest[:12] if digest else "-"))
        if state == "record" and digest:
            recorded[model.label] = digest
        elif state == "MISMATCH":
            mismatched += 1
    print(render_table(rows, ("entry", "state", "sha256")))
    if not recorded:
        print("[OK] no missing digest could be recorded")
    elif not apply:
        print(f"[NEXT] --apply records {len(recorded)} digest(s)")
    else:
        _apply_digests(recorded, seams=active)
    return int(bool(mismatched))


def _label_verbs(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int | None:
    if args.command == "rename":
        old = _model_for(args.old)
        if old.label == args.new:
            parser.error("old and new are the same catalog entry")
        return command_rename(old, args.new, args.apply, args.include_docs, args.include_tests)
    if args.command == "replace":
        old, new = _model_for(args.old), _model_for(args.new)
        if old.label == new.label:
            parser.error("old and new are the same catalog entry")
        return command_replace(old, new, args.apply, args.include_docs, args.include_tests, args.download)
    if args.command == "recategorize":
        return command_recategorize(_model_for(args.label), args.category, args.apply)
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = add_subcommands(parser)
    status = sub.add_parser("status", help="Show one catalog entry and its references")
    status.add_argument("label")
    where = sub.add_parser("where", help="List every reference and source mention")
    where.add_argument("label")
    remove = sub.add_parser("remove", help="Replace references with --to NEW, or delete with --delete-only")
    remove.add_argument("label")
    remove.add_argument("--to", metavar="NEW", help="Replace the old model with this label (default mode)")
    remove.add_argument(
        "--delete-only", action="store_true", help="Delete without a replacement. Rewrite or report references."
    )
    remove.add_argument("--strip-references", action="store_true", help="Delete standalone reference lines in code")
    remove.add_argument(
        "--retire-profiles",
        action="store_true",
        help="Move matching LLAMACPP_PROFILES entries, their assignments, and their INI to retired/",
    )
    remove.add_argument("--include-docs", action="store_true", help="Also rewrite maintained Markdown docs")
    remove.add_argument("--include-tests", action="store_true", help="Also rewrite maintained test fixtures")
    remove.add_argument(
        "--purge",
        action="store_true",
        help="Full removal in one flag: strip references, include docs and tests, retire matching profiles",
    )
    remove.add_argument("--download", action="store_true", help="Fetch the replacement first when it is missing")
    remove.add_argument("--force", action="store_true", help="Proceed despite references that were not rewritten")
    remove.add_argument("--apply", action="store_true", help="Edit catalog.json and move files to trash")
    rename = sub.add_parser("rename", help="Rename a label. references follow, the weight stays put")
    rename.add_argument("old")
    rename.add_argument("new")
    rename.add_argument(
        "--apply", action="store_true", help="Rewrite referencing files, rename in catalog.json, regenerate ids"
    )
    rename.add_argument("--include-docs", action="store_true", help="Also rewrite maintained Markdown docs")
    rename.add_argument("--include-tests", action="store_true", help="Also rewrite maintained test fixtures")
    recategorize = sub.add_parser("recategorize", help="Change one entry's catalog category. weights stay put")
    recategorize.add_argument("label")
    recategorize.add_argument("category", choices=catalog.CATEGORIES)
    recategorize.add_argument("--apply", action="store_true", help="Edit the owning catalog and regenerate ids")
    replace = sub.add_parser("replace", help="Rewrite references and retire the old model")
    replace.add_argument("old")
    replace.add_argument("new")
    replace.add_argument("--apply", action="store_true", help="Rewrite files, edit catalog.json and move weights")
    replace.add_argument("--include-docs", action="store_true", help="Also rewrite maintained Markdown docs")
    replace.add_argument("--include-tests", action="store_true", help="Also rewrite maintained test fixtures")
    replace.add_argument("--download", action="store_true", help="Fetch the new model first when it is missing")
    add = sub.add_parser("add", help="Append a catalog entry")
    add.add_argument("--category", required=True, choices=catalog.CATEGORIES)
    add.add_argument("--label", required=True)
    add.add_argument("--filename", required=True)
    add.add_argument("--url")
    add.add_argument("--notes", default="")
    add.add_argument("--sha256")
    add.add_argument("--source-page")
    add.add_argument("--apply", action="store_true")
    add.add_argument("--overlay", action="store_true", help="Append to the local overlay instead of the catalog")
    add.add_argument("--download", action="store_true", help="Download after adding")
    normalize = sub.add_parser("normalize", help="Rewrite catalog files without stored group fields")
    normalize.add_argument("--apply", action="store_true", help="Rewrite the catalog files and regenerate ids")
    link_language = sub.add_parser("link-language", help="Link a catalog model to a language distribution")
    link_language.add_argument("label")
    link_language.add_argument("distribution")
    link_language.add_argument("--apply", action="store_true", help="Edit model_languages.json")
    digests = sub.add_parser("digests", help="Record a missing sha256 from the Hub when the file matches it")
    digests.add_argument("--apply", action="store_true", help="Write the digests into the owning catalog")
    evidence = sub.add_parser(
        "evidence", help="Move evidence runs naming only this model under removed/ (preview without --apply)"
    )
    evidence.add_argument("label")
    evidence.add_argument("--name", action="append", default=[], help="Extra model name to match in reports")
    evidence.add_argument("--apply", action="store_true", help="Move the runs")
    args = parser.parse_args(argv)
    if args.command in ("status", "where"):
        model = _model_for(args.label)
        return _command_status(model)
    if args.command == "remove":
        return _dispatch_remove(args, parser)
    renamed = _label_verbs(args, parser)
    if renamed is not None:
        return renamed
    if args.command == "normalize":
        return normalize_catalog(args.apply)
    if args.command == "link-language":
        return _command_link_language(args.label, args.distribution, args.apply)
    if args.command == "digests":
        return _command_digests(args.apply)
    if args.command == "evidence":
        return command_evidence(args.label, args.apply, tuple(args.name))
    return _command_add(args)


if __name__ == "__main__":
    raise SystemExit(main())
