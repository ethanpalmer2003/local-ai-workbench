"""Inspect, locate, add, replace and safely retire model-catalog weights.

- `where LABEL` lists catalog/runtime/workflow/Strata references and source mentions.
- `remove LABEL --to NEW` is the default replacement: rewrites active references,
  removes the old catalog entry, and moves the old weights to trash. `replace OLD NEW`
  is the same operation under its older name. Strata native configs are a boundary.
- `remove LABEL --delete-only` removes without a replacement. `--strip-references`
  deletes standalone label/path lines, while anything left blocks `--apply` unless
  `--force` is given. `--apply` edits catalog.json and regenerates ids.py.
- `remove LABEL --delete-only --retire-profiles` also moves the matching
  `LLAMACPP_PROFILES` entries and their assignments to `retired/profiles.py` and their
  INI to `retired/`, reporting the helper functions and docs it leaves behind.
- `digests --apply` records a missing sha256 from the Hub's LFS oid, but only where
  the installed file hashes to it. A mismatch is reported and nothing is written.
- Evidence separation: an applied `remove` also moves evidence runs that name only the removed
  model under each evidence root's `removed/` segment, mirroring the run's original path. Runs
  that also name an in-use model stay put: comparative evidence for a live model is active
  evidence. `evidence LABEL [--apply]` performs the same sweep for a model that is already gone.
"""

import argparse
import json
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import huggingface_hub

from scripts.config import project_config as project_cfg
from scripts.config.llamacpp.profiles import LLAMACPP_PROFILES
from scripts.config.models import api as model_cfg
from scripts.config.models import catalog
from scripts.config.trash import trash_dir
from scripts.download.models import download_catalog, model_sync, transfer, updates
from scripts.download.models import download_catalog as download
from scripts.shared.cli import add_subcommands
from scripts.shared.io.lines import count_matching, remove_matching_lines
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import emit_findings
from scripts.shared.tables import render_grouped_table, render_table
from scripts.tools.maintenance.model_evidence import (
    REMOVED_SEGMENT,
    active_needles,
    command_evidence,
    find_evidence_runs,
    model_needles,
    move_evidence_runs,
    print_evidence,
)
from scripts.tools.maintenance.profile_retirement import (
    PROFILES_PATH,
    RETIRED_PROFILES_PATH,
    ProfileRetirement,
    move_retired_inis,
    retired_append,
    retirement_plan,
)


@dataclass(frozen=True)
class Mention:
    path: Path
    line: int
    text: str


def model_for(value: str) -> model_cfg.ModelDownload:
    path = Path(value)
    for model in catalog.load_catalog():
        if model.label == value or model.path == path:
            return model
    raise SystemExit(f"[FAIL] Unknown catalog label or path: {value}")


def path_matches(candidate: Path, model_path: Path) -> bool:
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
        if path_matches(ref.path, model.path)
    ]
    try:
        found.extend(ref for ref in model_sync.strata_references() if path_matches(ref.path, model.path))
    except (OSError, ValueError, KeyError) as error:
        warnings.append(f"Strata references unavailable: {error}")
    return found, warnings


def _excluded(path: Path) -> bool:
    return bool({"output", "old", "retired", "__pycache__"} & set(path.parts))


def mention_files() -> list[Path]:
    files = set(model_sync.source_files())
    files.update(project_cfg.TEST_CASES_DIR.rglob("*.py"))
    files.update(project_cfg.CONFIG_DIR.rglob("*.md"))
    files.update((project_cfg.BASE_DIR / "notes").rglob("*.md"))
    files.add(project_cfg.BASE_DIR / "README.md")
    return sorted(file for file in files if file.is_file() and not _excluded(file))


def mentions(model: model_cfg.ModelDownload) -> list[Mention]:
    needles = {model.label, model.path.name, model.destination}
    found: list[Mention] = []
    for file in mention_files():
        try:
            lines = file.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError:
            continue
        for number, text in enumerate(lines, 1):
            if any(needle and needle in text for needle in needles):
                found.append(Mention(file, number, text.strip()))
    return found


def blocker_lines(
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


def entry_json(model: model_cfg.ModelDownload) -> str:
    return json.dumps(catalog.entry_dict(model), indent=2)


def installed_files(model: model_cfg.ModelDownload) -> list[Path]:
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


def trash_target(source: Path, stamp: str) -> Path:
    try:
        relative = source.resolve().relative_to(project_cfg.BASE_DIR)
    except ValueError:
        relative = Path(source.name)
    return trash_dir() / "model_admin" / stamp / relative


def backup_file(source: Path, stamp: str) -> Path | None:
    if not source.is_file():
        return None
    target = trash_target(source, stamp)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    print(f"[BACKUP] {source} -> {target}")
    return target


def move_to_trash(source: Path, stamp: str) -> None:
    target = trash_target(source, stamp)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))
    print(f"[OK] {source} -> {target}")


def run_model_sync() -> int:
    """unreferenced personal files are warnings, not a failed removal."""
    result = subprocess.run(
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


def print_model(model: model_cfg.ModelDownload) -> None:
    refs, warnings = references(model)
    found_mentions = mentions(model)
    print(f"[INFO] Label    : {model.label}")
    print(f"[INFO] Group    : {model.group}")
    print(f"[INFO] Path     : {model.path} ({'installed' if model.path.is_file() else 'missing'})")
    print(f"[INFO] Roles    : {', '.join(model.roles) or '-'}")
    print(f"[INFO] Catalog  : {'required' if model.in_use else 'inactive'}")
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
        emit_findings([f"{display_path(item.path)}:{item.line}: {item.text}" for item in found_mentions[:80]])
        if len(found_mentions) > 80:
            print(f"  [INFO] ... {len(found_mentions) - 80} more")
    blockers = blocker_lines(model, refs, found_mentions)
    if blockers:
        print("\n[INFO] Blocking references (remove/replace these first):")
        emit_findings(blockers[:80])
    emit_findings(warnings)
    print(f"\n[INFO] Catalog source: {catalog.CATALOG_PATH.relative_to(project_cfg.BASE_DIR)}")
    print("Catalog entry:\n" + entry_json(model))


def command_status(model: model_cfg.ModelDownload) -> int:
    print_model(model)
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


def strip_references(
    model: model_cfg.ModelDownload,
    include_docs: bool,
    include_tests: bool,
    expected_removed: dict[Path, int] | None = None,
) -> tuple[list[tuple[Path, str]], list[str]]:
    """Delete standalone reference lines and return the rest for a human to decide.

    Metadata JSON rows that become empty lose the whole row. `expected_removed` counts the standalone
    lines an earlier scan found per file. A file whose count moved since that scan is left rewritten by
    nobody and reported as a blocker, never silently kept.
    """
    needles = {model.label, model.path.name, model.destination}

    def standalone(line: str) -> bool:
        return _mentions_needle(line, needles) and _line_is_only_reference(line, needles)

    changed: list[tuple[Path, str]] = []
    leftovers: list[str] = []
    for file in rewrite_files(include_docs, include_tests):
        text = file.read_text(encoding="utf-8-sig", errors="replace")
        if file.parent == catalog.CATALOG_PATH.parent and file.name in {"model_languages.json", "model_quality.json"}:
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
        for line in lines:
            if _mentions_needle(line, needles) and not _line_is_only_reference(line, needles):
                leftovers.append(f"{display_path(file)}: {line.strip()}")
        if removed:
            changed.append((file, "".join(kept)))
    return changed, leftovers


def _removal_plan(
    model: model_cfg.ModelDownload,
    strip: bool,
    include_docs: bool,
    include_tests: bool,
    retirement: ProfileRetirement | None = None,
) -> tuple[list[str], list[tuple[Path, str]], list[Path]]:
    """the profile references this move handles are not blockers, and neither are the.

    mentions on the lines the retirement itself removes from the profiles file.
    """
    refs, _ = references(model)
    found = mentions(model)
    blockers = blocker_lines(model, refs, found)
    changed: list[tuple[Path, str]] = []
    if strip:
        needles = {model.label, model.path.name, model.destination}
        rewrite = set(rewrite_files(include_docs, include_tests))
        expected: dict[Path, int] = {}
        for item in found:
            if item.path in rewrite and _line_is_only_reference(item.text, needles):
                expected[item.path] = expected.get(item.path, 0) + 1
        changed, leftovers = strip_references(model, include_docs, include_tests, expected)
        blockers = [*blockers, *leftovers]
    if retirement is not None:
        prefixes = ("LLAMACPP_PROFILES[", f"{display_path(PROFILES_PATH)}:", f"{PROFILES_PATH}:")
        blockers = [line for line in blockers if not line.startswith(prefixes)]
        if retirement.names:
            changed.append((PROFILES_PATH, retirement.updated_text))
    return blockers, changed, installed_files(model)


def _apply_removal(
    model: model_cfg.ModelDownload,
    changed: list[tuple[Path, str]],
    files: list[Path],
    stamp: str,
    retirement: ProfileRetirement | None = None,
) -> None:
    for file, updated in changed:
        backup_file(file, stamp)
        file.write_text(updated, encoding="utf-8")
        print(f"[OK] {display_path(file)}")
    if retirement is not None and retirement.names:
        backup_file(RETIRED_PROFILES_PATH, stamp)
        existing = RETIRED_PROFILES_PATH.read_text(encoding="utf-8")
        RETIRED_PROFILES_PATH.write_text(existing + retired_append(model, retirement), encoding="utf-8")
        print(f"[OK] {display_path(RETIRED_PROFILES_PATH)}")
        move_retired_inis(retirement)
    home = catalog.entry_home(model.label)
    backup_file(home, stamp)
    removed = catalog.remove_entry(model.label)
    if removed is None:
        print(f"[WARN] {model.label} is not listed in any catalog file; the weights were still retired.")
    else:
        catalog.write_ids()
        print(f"[OK] Removed {model.label} from {display_path(removed)}")
    for file in files:
        move_to_trash(file, stamp)


def _plan_retirement(model: model_cfg.ModelDownload, retire_profiles: bool) -> ProfileRetirement | None:
    """The profile retirement a delete-only removal asked for, printed before the plan."""
    if not retire_profiles:
        return None
    retirement = retirement_plan(model, PROFILES_PATH.read_text(encoding="utf-8"), LLAMACPP_PROFILES)
    docs = [item for item in mentions(model) if item.path.suffix == ".md"]
    _print_retirement(model, retirement, docs)
    return retirement


def _planned_evidence(model: model_cfg.ModelDownload) -> list[Path]:
    """Evidence runs the removal will move, previewed in the plan."""
    runs = find_evidence_runs(model_needles(model), active_needles(model.label))
    print_evidence(runs)
    return runs


def _apply_evidence(runs: list[Path]) -> None:
    if runs:
        print(f"[INFO] Moving {len(runs)} evidence run(s) under {REMOVED_SEGMENT}/:")
        move_evidence_runs(runs)


def command_remove(
    model: model_cfg.ModelDownload,
    apply: bool,
    *,
    to: str | None = None,
    strip: bool = False,
    include_docs: bool = False,
    include_tests: bool = False,
    download: bool = False,
    force: bool = False,
    retire_profiles: bool = False,
) -> int:
    if to is not None:
        new = model_for(to)
        if new.label == model.label:
            print("[FAIL] replacement equals old model")
            return 1
        return command_replace(model, new, apply, include_docs, include_tests, download)
    retirement = _plan_retirement(model, retire_profiles)
    blockers, changed, files = _removal_plan(model, strip, include_docs, include_tests, retirement)
    evidence_runs = _planned_evidence(model)
    if strip:
        _print_changes(changed)
    print(f"[INFO] Remove {model.label}")
    if files:
        print(render_table([[trash_target(file, "<run>")] for file in files], ("move",)))
    if not files:
        print("  [WARN] No installed file; cleaning the catalog/references only.")
    if blockers and not force:
        print("\n[FAIL] Refusing removal; still referenced:")
        emit_findings(blockers[:80])
        if not strip:
            print("\n[NEXT] --to NEW replaces references; --delete-only --strip-references for standalone lines")
        return 1
    if not apply:
        print("\n[NEXT] --apply edits catalog, moves files to trash")
        return 0
    _apply_removal(model, changed, files, str(time.time_ns()), retirement)
    _apply_evidence(evidence_runs)
    return run_model_sync()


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


def replacement_pairs(old: model_cfg.ModelDownload, new: model_cfg.ModelDownload) -> list[tuple[str, str]]:
    pairs = [(old.label, new.label), (str(old.path), str(new.path))]
    if old.filename and new.filename and old.filename != new.filename:
        pairs.append((old.filename, new.filename))
    if old.path.name != new.path.name:
        pairs.append((old.path.name, new.path.name))
    if old.destination != new.destination:
        pairs.append((old.destination, new.destination))
    return sorted((pair for pair in pairs if pair[0] and pair[0] != pair[1]), key=lambda pair: -len(pair[0]))


def _replace_report(old: model_cfg.ModelDownload, new: model_cfg.ModelDownload) -> list[str]:
    """Print what changes and return Strata references that block an apply."""
    refs, _ = references(old)
    found_mentions = mentions(old)
    strata = [f"{ref.source}: {ref.path}" for ref in refs if ref.source.startswith("Strata:")]
    strata += [
        f"{display_path(item.path)}:{item.line}: {item.text}" for item in found_mentions if "strata" in item.path.parts
    ]
    print("\n[INFO] Old references:")
    if refs:
        print(render_table([[str(ref.source), str(ref.path)] for ref in refs], ("source", "path")))
    print("\n[INFO] Substitutions:")
    for source, target in replacement_pairs(old, new):
        print(f"  {source} -> {target}")
    if strata:
        print("\n[FAIL] Strata config references old paths:")
        emit_findings(strata)
    return strata


def _replacement_changes(
    old: model_cfg.ModelDownload, new: model_cfg.ModelDownload, include_docs: bool, include_tests: bool
) -> list[tuple[Path, str]]:
    pairs = replacement_pairs(old, new)
    changed: list[tuple[Path, str]] = []
    for file in rewrite_files(include_docs, include_tests):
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


def _retire_old(old: model_cfg.ModelDownload, new: model_cfg.ModelDownload, stamp: str) -> None:
    old_files = installed_files(old)
    if old_files:
        for file in old_files:
            move_to_trash(file, stamp)
    else:
        print(f"[WARN] No installed file for {old.label}; references were changed only.")
    if not new.path.is_file():
        print(f"[WARN] {new.label} is not installed; references now point at a missing file.")


def _apply_replacement(
    old: model_cfg.ModelDownload, new: model_cfg.ModelDownload, changed: list[tuple[Path, str]], stamp: str
) -> None:
    backup_file(catalog.entry_home(old.label), stamp)
    for file, updated in changed:
        backup_file(file, stamp)
        file.write_text(updated, encoding="utf-8")
        print(f"[OK] {display_path(file)}")
    catalog.remove_entry(old.label)
    catalog.write_ids()
    _retire_old(old, new, stamp)


def command_replace(
    old: model_cfg.ModelDownload,
    new: model_cfg.ModelDownload,
    apply: bool,
    include_docs: bool,
    include_tests: bool = False,
    download: bool = False,
) -> int:
    print(f"[INFO] Replace {old.label} -> {new.label}")
    strata = _replace_report(old, new)
    if strata and apply:
        print("[INFO] Update the native Strata model/mmproj paths manually first; nothing was changed.")
        return 1
    changed = _replacement_changes(old, new, include_docs, include_tests)
    _print_changes(changed)
    if not apply:
        if download and not new.path.is_file():
            print(f"\n[INFO] --apply would download {new.label} before rewriting references.")
        _print_dry_run(include_docs, include_tests)
        return 0
    if download and not new.path.is_file():
        download_catalog.download_model(new)
    stamp = str(time.time_ns())
    _apply_replacement(old, new, changed, stamp)
    print(f"[OK] Removed {old.label}; kept {new.label}")
    return run_model_sync()


def command_add(args: argparse.Namespace) -> int:
    entry = {
        "category": args.category,
        "group": args.group,
        "label": args.label,
        "filename": args.filename,
        "url": args.url,
        "in_use": args.in_use,
        "notes": args.notes,
        "sha256": args.sha256,
        "roles": list(args.roles or []),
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
        print(f"[FAIL] {error}")
        return 1
    print(json.dumps(entry, indent=2))
    if not args.apply:
        print(f"\n[NEXT] --apply appends this entry to {display_path(target)}")
        return 0
    stamp = str(time.time_ns())
    backup_file(target, stamp)
    catalog.upsert_entry(entry, target)
    if target == catalog.CATALOG_PATH:
        catalog.write_ids()
    print(f"[OK] Added {args.label} to {display_path(target)}")
    if args.download:
        download.download_model(catalog.get(args.label))
    return run_model_sync()


def _digest_state(model: model_cfg.ModelDownload, api: updates.Hub) -> tuple[str, str | None]:
    """What the audit can say about one installed entry, and the digest when it may be recorded."""
    if model.sha256 or not model.path.is_file():
        return "", None
    digest = updates.upstream_digest(model, api)
    if digest is None:
        return "no upstream digest", None
    if transfer.file_digest(model.path) != digest:
        return "MISMATCH", None
    return "record", digest


def _apply_digests(recorded: dict[str, str]) -> None:
    """Write the digests into the file that lists each entry, in place, so the catalog keeps its order."""
    homes = {catalog.entry_home(label) for label in recorded}
    stamp = str(time.time_ns())
    for home in homes:
        backup_file(home, stamp)
    for home in sorted(homes):
        entries = catalog.load_entries(home)
        for entry in entries:
            if str(entry.get("label")) in recorded:
                entry["sha256"] = recorded[str(entry["label"])]
        catalog.save_catalog(entries, home)
    catalog.write_ids()
    print(f"[OK] recorded {len(recorded)} digest(s)")


def command_digests(apply: bool) -> int:
    """Record a missing sha256 from the Hub's LFS oid, after the installed file proves equal.

    The Hub publishes the digest at the pinned revision. The installed copy is hashed first, so a file
    that drifted is reported instead of being given a digest it does not have.
    """
    api = huggingface_hub.HfApi(token=project_cfg.HF_TOKEN)
    rows: list[tuple[str, str, str]] = []
    recorded: dict[str, str] = {}
    mismatched = 0
    for model in model_cfg.MODELS:
        state, digest = _digest_state(model, api)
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
        _apply_digests(recorded)
    return int(bool(mismatched))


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
        "--delete-only", action="store_true", help="Delete without a replacement; rewrite or report references"
    )
    remove.add_argument("--strip-references", action="store_true", help="Delete standalone reference lines in code")
    remove.add_argument(
        "--retire-profiles",
        action="store_true",
        help="Move matching LLAMACPP_PROFILES entries, their assignments, and their INI to retired/",
    )
    remove.add_argument("--include-docs", action="store_true", help="Also rewrite maintained Markdown docs")
    remove.add_argument("--include-tests", action="store_true", help="Also rewrite maintained test fixtures")
    remove.add_argument("--download", action="store_true", help="Fetch the replacement first when it is missing")
    remove.add_argument("--force", action="store_true", help="Proceed despite references that were not rewritten")
    remove.add_argument("--apply", action="store_true", help="Edit catalog.json and move files to trash")
    replace = sub.add_parser("replace", help="Rewrite references and retire the old model")
    replace.add_argument("old")
    replace.add_argument("new")
    replace.add_argument("--apply", action="store_true", help="Rewrite files, edit catalog.json and move weights")
    replace.add_argument("--include-docs", action="store_true", help="Also rewrite maintained Markdown docs")
    replace.add_argument("--include-tests", action="store_true", help="Also rewrite maintained test fixtures")
    replace.add_argument("--download", action="store_true", help="Fetch the new model first when it is missing")
    add = sub.add_parser("add", help="Append a catalog entry")
    add.add_argument("--category", required=True, choices=catalog.CATEGORIES)
    add.add_argument("--group", required=True)
    add.add_argument("--label", required=True)
    add.add_argument("--filename", required=True)
    add.add_argument("--url")
    add.add_argument("--in-use", action="store_true")
    add.add_argument("--notes", default="")
    add.add_argument("--sha256")
    add.add_argument("--roles", nargs="+")
    add.add_argument("--source-page")
    add.add_argument("--apply", action="store_true")
    add.add_argument("--overlay", action="store_true", help="Append to the local overlay instead of the catalog")
    add.add_argument("--download", action="store_true", help="Download after adding")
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
        model = model_for(args.label)
        return command_status(model)
    if args.command == "remove":
        if args.to is None and not args.delete_only:
            parser.error("choose --to NEW for replacement, or --delete-only for removal")
        if args.retire_profiles and args.to is not None:
            parser.error("--retire-profiles needs --delete-only; a replacement rewrites the profiles")
        return command_remove(
            model_for(args.label),
            args.apply,
            to=args.to,
            strip=args.strip_references,
            include_docs=args.include_docs,
            include_tests=args.include_tests,
            download=args.download,
            force=args.force,
            retire_profiles=args.retire_profiles,
        )
    if args.command == "replace":
        old, new = model_for(args.old), model_for(args.new)
        if old.label == new.label:
            parser.error("old and new are the same catalog entry")
        return command_replace(old, new, args.apply, args.include_docs, args.include_tests, args.download)
    if args.command == "digests":
        return command_digests(args.apply)
    if args.command == "evidence":
        return command_evidence(args.label, args.apply, tuple(args.name))
    return command_add(args)


if __name__ == "__main__":
    raise SystemExit(main())
