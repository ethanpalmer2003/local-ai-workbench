"""Rewrite literal data-path prefixes inside config files after a model directory move.

The model roots live in `project_config.COMPONENTS`. JSON, YAML and `.kcpps` configs still carry
literal paths. This tool replaces repo-relative path prefixes in scanned files, handling both
forward-slash and backslash spellings. A dry run prints the affected files. `--apply` writes them.
"""

import argparse
import re
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.io import atomic
from scripts.shared.io.paths import display_path
from scripts.shared.tables import render_table
from scripts.tools.maintenance.rename_path import parse_moves

TEXT_SUFFIXES = frozenset(
    {
        ".json",
        ".jsonc",
        ".yaml",
        ".yml",
        ".kcpps",
        ".py",
        ".md",
        ".bat",
        ".ps1",
        ".sh",
        ".cjs",
        ".mjs",
        ".js",
        ".ini",
        ".toml",
    }
)
DEFAULT_ROOTS = ("scripts/config",)


def _parse_pairs(values: list[str]) -> list[tuple[str, str]]:
    """OLD=NEW repo-relative prefixes, longest old prefix first."""
    return sorted(parse_moves(values).items(), key=lambda pair: -len(pair[0]))


def _replacements(pairs: list[tuple[str, str]]) -> list[tuple[re.Pattern[str], str]]:
    replacements: list[tuple[re.Pattern[str], str]] = []
    for old, new in pairs:
        for separator in ("/", "\\"):
            form = old.replace("/", separator)
            pattern = re.compile(re.escape(form) + r"(?![\w.-])")
            replacements.append((pattern, new.replace("/", separator)))
    return replacements


def _rewrite_text(text: str, pairs: list[tuple[str, str]]) -> str:
    """Replace every data-path prefix in one text, keeping path boundaries intact."""
    for pattern, replacement in _replacements(pairs):
        text = pattern.sub(lambda _match, value=replacement: value, text)
    return text


def _candidate_files(roots: list[Path]) -> list[Path]:
    files: list[Path] = []
    for root in roots:
        if root.is_file():
            files.append(root)
            continue
        if not root.is_dir():
            continue
        files.extend(path for path in root.rglob("*") if path.is_file() and path.suffix.lower() in TEXT_SUFFIXES)
    return sorted(set(files))


def _plan_changes(values: list[str], roots: list[str]) -> list[tuple[Path, str, str]]:
    """Files whose text changes, with their original and rewritten content."""
    pairs = _parse_pairs(values)
    base = project_cfg.BASE_DIR
    selected = [base / root for root in (roots or DEFAULT_ROOTS)]
    changed: list[tuple[Path, str, str]] = []
    for path in _candidate_files(selected):
        text = path.read_text(encoding="utf-8")
        updated = _rewrite_text(text, pairs)
        if updated != text:
            changed.append((path, text, updated))
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("moves", nargs="+", metavar="OLD=NEW", help="repo-relative path prefixes to rewrite")
    parser.add_argument("--root", action="append", help="file or folder to scan. default scripts/config")
    parser.add_argument("--apply", action="store_true", help="write the rewritten files")
    args = parser.parse_args(argv)
    changed = _plan_changes(args.moves, args.root or [])
    if not changed:
        print("[OK] no config file spells the old path")
        return 0
    print(render_table([[display_path(path)] for path, _text, _updated in changed], ("file",)))
    if not args.apply:
        print(f"\n[NEXT] --apply rewrites {len(changed)} file(s)")
        return 0
    for path, _text, updated in changed:
        atomic.write_text(path, updated)
        print(f"[OK] {display_path(path)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
