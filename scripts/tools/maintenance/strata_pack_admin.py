"""Inspect and retire a Strata pack with the model shards it was converted from."""

import argparse
import json
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config import trash
from scripts.shared.tables import render_table

STRATA_MODELS = project_cfg.component("strata").models_dir
PACKS = STRATA_MODELS / "packs"
MODELS = STRATA_MODELS / "models"


def _checked(name: str) -> str:
    if not name or Path(name).name != name or name in (".", ".."):
        raise ValueError(f"Invalid pack name: {name!r}")
    return name


def pack_dir(name: str) -> Path:
    return PACKS / _checked(name)


def source_shards(name: str) -> tuple[str, ...]:
    """The GGUF shard names the pack conversion records as its source."""
    manifest = pack_dir(name) / "conversions.json"
    if not manifest.is_file():
        return ()
    try:
        payload = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    return tuple(str(item.get("name")) for item in payload.get("source_shards") or [] if item.get("name"))


def model_dirs(name: str) -> tuple[Path, ...]:
    """Model folders that hold any source shard, so split parts leave together."""
    shards = set(source_shards(name))
    if not shards or not MODELS.is_dir():
        return ()
    folders = {path.parent for path in MODELS.rglob("*.gguf") if path.name in shards}
    return tuple(sorted(folders))


def references(name: str) -> tuple[Path, ...]:
    """Tracked JSON configs that still name the pack."""
    needle = f"packs/{_checked(name)}"
    return tuple(
        path
        for path in sorted(project_cfg.CONFIG_DIR.rglob("*.json"))
        if needle in path.read_text(encoding="utf-8", errors="replace")
    )


def command_where(name: str) -> int:
    pack = pack_dir(name)
    shards = source_shards(name)
    folders = model_dirs(name)
    found = references(name)
    rows = [
        ["pack", str(pack), "yes" if pack.is_dir() else "no"],
        ["source shards", str(len(shards)), ", ".join(shards) or "-"],
        *[["model", str(folder), "yes" if folder.is_dir() else "no"] for folder in folders],
        *[["reference", str(path), "still names the pack"] for path in found],
    ]
    print(render_table(rows, ("kind", "path", "state")))
    return 1 if found else 0


def command_remove(name: str, apply: bool, force: bool, include: list[Path]) -> int:
    pack = pack_dir(name)
    targets = [pack, *model_dirs(name), *include]
    targets = [path for path in dict.fromkeys(targets) if path.exists()]
    found = references(name)
    print(f"Remove Strata pack {name}")
    for target in targets:
        print(f"  move -> {target}")
    if found and not force:
        print("\n[FAIL] Still referenced:")
        for path in found:
            print(f"  {path}")
        print("Update those configs or pass --force; nothing was moved.")
        return 1
    if not targets:
        print("  [WARN] No pack, model folder or include path exists; nothing to move.")
        return 0
    if not apply:
        print("\n[Dry run] Re-run with --apply to move these paths to trash.")
        return 0
    for target in targets:
        destination = trash.archive_path(target, project_cfg.BASE_DIR)
        if destination is not None:
            print(f"[OK] {target} -> {destination}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    where = sub.add_parser("where", help="Show the pack, its model folders and any config references")
    where.add_argument("name")
    remove = sub.add_parser("remove", help="Dry-run or move a pack, its model folders and extra paths to trash")
    remove.add_argument("name")
    remove.add_argument("--apply", action="store_true", help="Move the paths to trash")
    remove.add_argument("--force", action="store_true", help="Move even when a config still names the pack")
    remove.add_argument("--include", action="append", type=Path, default=[], help="Extra file or folder to move")
    args = parser.parse_args(argv)
    if args.command == "where":
        return command_where(args.name)
    return command_remove(args.name, args.apply, args.force, args.include)


if __name__ == "__main__":
    raise SystemExit(main())
