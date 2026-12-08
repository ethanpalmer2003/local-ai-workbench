"""List what the trash holds, where each entry came from, and when the pruner deletes it.

Read-only. Every dated folder is deleted two days after its day name, at the next gate run, so this
is the list to read before that happens. Entries moved by `trash.archive_path` carry an origin record.
`cleanup/` and `model_admin/` keep the source path in their own layout.
"""

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from scripts.config import trash
from scripts.shared.sizes import human_size
from scripts.tools.maintenance import cleanup, state_cleanup


@dataclass(frozen=True)
class Entry:
    day: str
    entry: str
    source: str
    reason: str
    size: str
    size_bytes: int
    deletes: str


def _dated(name: str) -> bool:
    try:
        datetime.strptime(name[:10], "%Y-%m-%d")
    except ValueError:
        return False
    return True


def _row(day: str, name: str, source: str, reason: str, path: Path, deletes: str, sizes: bool) -> Entry:
    total = state_cleanup.path_size(path) if sizes else 0
    return Entry(
        day=day,
        entry=name,
        source=source,
        reason=reason,
        size=human_size(total) if sizes else "-",
        size_bytes=total,
        deletes=deletes,
    )


def _cleanup_rows(day: str, folder: Path, deletes: str, sizes: bool) -> list[Entry]:
    # - cleanup keeps the source path in its layout, and one row per area is enough to judge the day
    return [
        _row(day, child.name, "-", "superseded evidence", child, deletes, sizes) for child in sorted(folder.iterdir())
    ]


def _model_rows(day: str, folder: Path, deletes: str, sizes: bool) -> list[Entry]:
    rows = []
    for stamp in sorted(path for path in folder.iterdir() if path.is_dir()):
        files = [path for path in stamp.rglob("*") if path.is_file()]
        if not files:
            rows.append(_row(day, stamp.name, "-", "no files", stamp, deletes, sizes))
            continue
        rows.extend(
            _row(day, path.name, path.relative_to(stamp).as_posix(), "moved by model_admin", path, deletes, sizes)
            for path in files
        )
    return rows


def entries(root: Path | None = None, day: str | None = None, sizes: bool = True) -> list[Entry]:
    """One row per archived run, model file or flat entry, newest day first."""
    root = trash.trash_root() if root is None else root
    if not root.is_dir():
        return []
    rows: list[Entry] = []
    days = sorted((path for path in root.iterdir() if path.is_dir() and _dated(path.name)), reverse=True)
    for folder in days:
        if day and folder.name != day:
            continue
        expires = date.fromisoformat(folder.name[:10]) + timedelta(days=cleanup.TRASH_DAYS)
        deletes = expires.isoformat()
        for entry in sorted(folder.iterdir()):
            if entry.name == trash.ORIGIN_DIR:
                continue
            if entry.name == "cleanup":
                rows.extend(_cleanup_rows(folder.name, entry, deletes, sizes))
            elif entry.name == "model_admin":
                rows.extend(_model_rows(folder.name, entry, deletes, sizes))
            else:
                origin = trash.read_origin(entry) or {}
                rows.append(
                    _row(
                        folder.name,
                        entry.name,
                        str(origin.get("source", "-")),
                        str(origin.get("reason", "")),
                        entry,
                        deletes,
                        sizes,
                    )
                )
    return rows


def _print(rows: list[Entry]) -> None:
    if not rows:
        print("Trash is empty.")
        return
    print(f"{'day':<12} {'entry':<44} {'size':>9} {'deletes':<10} {'source':<50} reason")
    for row in rows:
        print(
            f"{row.day:<12} {row.entry[:44]:<44} {row.size:>9} {row.deletes:<10} "
            f"{row.source[:50]:<50} {row.reason or '-'}"
        )
    total = sum(row.size_bytes for row in rows)
    days = sorted({row.day for row in rows})
    oldest = min((row.deletes for row in rows), default="-")
    print(
        f"\n{len(rows)} item(s) in {len(days)} day folder(s), about {total / 1024**3:.2f} GiB. "
        f"The oldest deletes at the next gate on or after {oldest}"
    )


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print machine-readable rows")
    parser.add_argument("--no-sizes", action="store_true", help="Skip walking each entry, for a fast list")
    parser.add_argument("--day", help="Only this YYYY-MM-DD folder")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    rows = entries(day=args.day, sizes=not args.no_sizes)
    if args.json:
        print(json.dumps([asdict(row) for row in rows], indent=2))
    else:
        _print(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
