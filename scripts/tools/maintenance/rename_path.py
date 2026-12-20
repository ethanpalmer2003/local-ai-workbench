"""Rename a tracked file or folder and repoint every reference in the same change."""

import argparse
import ast
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from scripts.shared import consent
from scripts.shared.io import atomic
from scripts.shared.tables import render_table
from scripts.tools.maintenance import rewrite_imports

ROOT_PRUNE = {"data", "frameworks", "trash", "graphify-out", "runs", ".qmd"}
PRUNE = rewrite_imports.EXCLUDED | ROOT_PRUNE
TEXT_SUFFIXES = {".md", ".py", ".bat", ".sh", ".ps1", ".yaml", ".yml", ".json", ".js", ".cjs", ".mjs"}

PathPair = tuple[str, str]
Planned = list[tuple[Path, int]]
LocalForms = dict[Path, list[PathPair]]


class DottedPair(NamedTuple):
    """One dotted module name before and after a move."""

    old: str
    new: str


class CollapsedRename(NamedTuple):
    """One collapsed package's import, with the parent and module name it moves under."""

    old_package: str
    old_name: str
    new_package: str
    new_name: str


FROM_IMPORT = re.compile(r"^(?P<head>\s*from\s+(?P<package>[\w.]+)\s+import\s+)(?P<names>[^\n]+)$", re.MULTILINE)
ROOT = Path(__file__).resolve().parents[3]
UNSCANNED_SUFFIXES = frozenset({".html", ".css", ".txt", ".ini", ".cfg", ".toml", ".diff", ".patch"})
UNSCANNED_PRUNE = {"data", "frameworks", "trash", "graphify-out", "runs", ".qmd", "__pycache__", ".venv"}


def _parse_moves(values: list[str]) -> dict[str, str]:
    """Repo-relative OLD=NEW pairs, refusing anything that escapes the workspace.

    a drive letter is absolute on Windows even though
    PurePosixPath does not say so
    """
    moves: dict[str, str] = {}
    for value in values:
        old, separator, new = value.partition("=")
        if not separator or not old or not new:
            raise ValueError(f"Expected OLD_PATH=NEW_PATH, got {value!r}")
        for candidate in (old, new):
            path = PurePosixPath(candidate.replace("\\", "/"))
            if path.is_absolute() or ".." in path.parts or re.match(r"^[A-Za-z]:", candidate):
                raise ValueError(f"Paths must stay inside the workspace: {candidate!r}")
        if old in moves and moves[old] != new:
            raise ValueError(f"Conflicting mappings for {old!r}")
        moves[old.replace("\\", "/")] = new.replace("\\", "/")
    return moves


def _reference_forms(old: str, new: str, bare: bool = True) -> list[tuple[str, str]]:
    """Every spelling a reference can take, longest first so a path wins over a basename.

    The bare basename is only a reference when the tree holds one file by that name: rewriting
    every `README.md` because one of forty moved is how a rename corrupts a repository.
    """
    pairs: list[tuple[str, str]] = []
    if "/" in old:
        pairs.append((old, new))
        pairs.append((old.replace("/", "\\"), new.replace("/", "\\")))
    old_name, new_name = PurePosixPath(old).name, PurePosixPath(new).name
    if bare and old_name != new_name and PurePosixPath(old).suffix:
        pairs.append((old_name, new_name))
    return sorted(pairs, key=lambda pair: len(pair[0]), reverse=True)


def _dotted_forms(old: str, new: str) -> list[DottedPair]:
    """A moved Python module is also imported by its dotted name, which a path rewrite never sees.

    A package `__init__.py` keeps the package name, so it has no dotted form of its own.
    """
    old_path, new_path = PurePosixPath(old), PurePosixPath(new)
    if old_path.suffix != ".py" or new_path.suffix != ".py":
        return []
    if old_path.name == "__init__.py" or len(old_path.parts) < 2:
        return []
    return [DottedPair(".".join(old_path.with_suffix("").parts), ".".join(new_path.with_suffix("").parts))]


def _ensure_package_init(target: Path) -> None:
    """A moved .py file into a new folder needs an __init__ there, or its dotted name breaks."""
    if target.suffix != ".py":
        return
    parent = target.parent
    if any(parent.glob("*.py")) and not (parent / "__init__.py").is_file():
        (parent / "__init__.py").write_text("", encoding="utf-8")


def _move_paths(moves: dict[str, str], dry_run: bool, root: Path = ROOT) -> None:
    for old, new in moves.items():
        if not (root / old).exists():
            raise FileNotFoundError(f"Nothing to move at {old}")
        if (root / new).exists():
            raise FileExistsError(f"Target already exists: {new}")
        print(f"[MOVE] {old} -> {new}")
        if dry_run:
            continue
        (root / new).parent.mkdir(parents=True, exist_ok=True)
        tracked = subprocess.run(
            ["git", "ls-files", "--error-unmatch", old], cwd=root, capture_output=True, text=True, check=False
        )
        if tracked.returncode == 0:
            subprocess.run(["git", "mv", old, new], cwd=root, check=True)
        else:
            (root / old).rename(root / new)
        _ensure_package_init(root / new)


def _kept_subfolders(folder: Path, root: Path, subfolders: list[str]) -> list[str]:
    """Subfolders a walk may enter: workspace trees drop out only at the scan root."""
    blocked = PRUNE if folder == root else rewrite_imports.EXCLUDED
    return [name for name in subfolders if name not in blocked]


def _text_files(root: Path) -> Iterable[Path]:
    """Prune the excluded trees while walking. A workspace walk through 700k files takes minutes."""
    for folder, subfolders, files in os.walk(root):
        subfolders[:] = _kept_subfolders(Path(folder), root, subfolders)
        for name in files:
            path = Path(folder) / name
            if path.suffix in TEXT_SUFFIXES:
                yield path


def _name_counts(root: Path) -> dict[str, int]:
    """How many files bear each basename under root, pruned like the text scan."""
    counts: dict[str, int] = {}
    for folder, subfolders, files in os.walk(root):
        subfolders[:] = _kept_subfolders(Path(folder), root, subfolders)
        for name in files:
            counts[name] = counts.get(name, 0) + 1
    return counts


def _rename_collapsed_imports(text: str, forms: list[CollapsedRename]) -> str:
    """`from old.package import module` becomes `from new.parent import renamed`, because the package is gone."""
    if not forms:
        return text

    def replace(match: re.Match[str]) -> str:
        """code that calls `old_name.thing()` keeps working, so the binding name is preserved."""
        for old_package, old_name, new_package, new_name in forms:
            if match.group("package") != old_package:
                continue
            names = []
            changed = False
            for name in match.group("names").split(","):
                word, _, alias = name.strip().partition(" as ")
                if word != old_name:
                    names.append(name.strip())
                    continue
                bound = alias.strip() if alias else old_name if new_name != old_name else ""
                names.append(f"{new_name} as {bound}" if bound else new_name)
                changed = True
            if not changed:
                return match.group(0)
            head = match.group("head")
            indent = head[: len(head) - len(head.lstrip())]
            return f"{indent}from {new_package} import {', '.join(names)}"
        return match.group(0)

    return FROM_IMPORT.sub(replace, text)


def _follow_from_imports(updated: str, original: str, moves: dict[str, str]) -> tuple[str, int]:
    """Rename usages bound by an unaliased from-import of a moved module.

    The import line already names the new module after the import rewrite, so usages spelled
    with the old leaf name follow it. An alias keeps its usages spelled with the alias.
    """
    try:
        tree = ast.parse(original)
    except SyntaxError:
        return updated, 0
    bound = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom) or node.module is None:
            continue
        for alias in node.names:
            if alias.asname is not None:
                continue
            for old_dotted, new_dotted in moves.items():
                old_package, _, old_leaf = old_dotted.rpartition(".")
                if node.module == old_package and alias.name == old_leaf:
                    bound[old_leaf] = new_dotted.rpartition(".")[2]
    hits = 0
    for old_leaf, new_leaf in bound.items():
        updated, count = re.subn(rf"(?<![\w.]){re.escape(old_leaf)}(?![\w])", new_leaf, updated)
        hits += count
    return updated, hits


def _rewrite_text(
    text: str,
    pairs: list[tuple[str, str]],
    dotted: list[DottedPair],
    path: Path,
    collapsed: list[CollapsedRename] | None = None,
    local: list[PathPair] | None = None,
) -> tuple[str, int]:
    """Apply every reference form to one file's text, and count the references that changed."""
    updated = text
    changes = 0
    for old, new in pairs:
        changes += updated.count(old)
        updated = updated.replace(old, new)
    for old, new in local or []:
        pattern = rf"(?<![\w]){re.escape(old)}(?![\w])"
        changes += len(re.findall(pattern, updated))
        updated = re.sub(pattern, lambda _match, replacement=new: replacement, updated)
    for old_package, old_name, _package, _name in collapsed or []:
        pattern = rf"^\s*from\s+{re.escape(old_package)}\s+import\s+[^\n]*\b{re.escape(old_name)}\b"
        changes += len(re.findall(pattern, updated, re.MULTILINE))
    updated = _rename_collapsed_imports(updated, collapsed or [])
    moves = {pair.old: pair.new for pair in dotted}
    if path.suffix == ".py":
        updated, imported = rewrite_imports.rewrite_source(updated, path, moves)
        updated, hits = _follow_from_imports(updated, text, moves)
        imported += hits
    else:
        updated, imported = rewrite_imports.rewrite_dotted(updated, moves)
    return updated, changes + imported


def _moved_forms(moves: dict[str, str]) -> list[DottedPair]:
    """The dotted forms a move produces, which do not depend on where the move happens."""
    return [pair for old, new in moves.items() for pair in _dotted_forms(old, new)]


def _pairs(moves: dict[str, str], root: Path = ROOT) -> tuple[list[tuple[str, str]], LocalForms]:
    """Path pairs, and the bare basenames each move may repoint, with the directories for each.

    A basename the tree holds once can only mean the moved file wherever a text file spells it bare.
    A parent README may do that for files in its subfolders. A shared basename is repointed only
    beside the moved file, where it cannot mean another file.
    """
    pairs = [pair for move, target in moves.items() for pair in _reference_forms(move, target, bare=False)]
    local: dict[Path, list[tuple[str, str]]] = {}
    counts: dict[str, int] | None = None
    directories: set[Path] | None = None
    for move, target in moves.items():
        old_name, new_name = PurePosixPath(move).name, PurePosixPath(target).name
        if old_name == new_name:
            continue
        if PurePosixPath(move).suffix:
            if counts is None:
                counts = _name_counts(root)
            if counts.get(old_name, 0) <= 1:
                if directories is None:
                    directories = {path.parent for path in _text_files(root)}
                for directory in directories:
                    local.setdefault(directory, []).append((old_name, new_name))
                continue
        directory = root / PurePosixPath(move).parent
        local.setdefault(directory, []).append((old_name, new_name))
    return pairs, local


def _rewrite_file(
    path: Path,
    pairs: list[tuple[str, str]],
    dotted: list[DottedPair],
    collapsed: list[CollapsedRename] | None,
    local: LocalForms,
) -> tuple[str, str, int]:
    text = path.read_text(encoding="utf-8", errors="replace")
    updated, changes = _rewrite_text(text, pairs, dotted, path=path, collapsed=collapsed, local=local.get(path.parent))
    return text, updated, changes


def _plan_forms(
    pairs: list[tuple[str, str]],
    dotted: list[DottedPair],
    root: Path = ROOT,
    collapsed: list[CollapsedRename] | None = None,
    local: LocalForms | None = None,
) -> Planned:
    """Every file a rewrite would touch and how many references each holds, without writing."""
    local = local or {}
    planned = []
    for path in _text_files(root):
        text, updated, changes = _rewrite_file(path, pairs, dotted, collapsed, local)
        if updated != text:
            planned.append((path, changes))
    return planned


def _preview(moves: dict[str, str], root: Path = ROOT) -> Planned:
    """Every file the rewrite would touch and how many references each holds, without writing."""
    pairs, local = _pairs(moves, root)
    dotted = _moved_forms(moves)
    return _plan_forms(pairs, dotted, root=root, local=local)


def _rewrite_forms(
    pairs: list[tuple[str, str]],
    dotted: list[DottedPair],
    dry_run: bool,
    root: Path = ROOT,
    collapsed: list[CollapsedRename] | None = None,
    local: LocalForms | None = None,
) -> list[Path]:
    """Apply one set of reference forms to every source file, writing only when asked."""
    local = local or {}
    changed = []
    for path in _text_files(root):
        text, updated, changes = _rewrite_file(path, pairs, dotted, collapsed, local)
        if updated == text:
            continue
        print(f"[UPDATE] {path.relative_to(root).as_posix()} ({changes} reference(s))")
        changed.append(path)
        if not dry_run:
            atomic.write_text(path, updated)
    return changed


def _rewrite_references(moves: dict[str, str], dry_run: bool, root: Path = ROOT) -> list[Path]:
    pairs, local = _pairs(moves, root)
    dotted = _moved_forms(moves)
    return _rewrite_forms(pairs, dotted, dry_run=dry_run, root=root, local=local)


class Collapse(NamedTuple):
    """A one-module package, the module it holds, and the forms that fold it into `target`."""

    package: Path
    module: Path
    init: Path
    pairs: list[tuple[str, str]]
    dotted: list[DottedPair]
    imports: list[CollapsedRename]


def _collapse_plan(package: str, target: str, root: Path = ROOT) -> Collapse:
    """Validate that `package` holds one module and one docstring `__init__`, then plan the fold.

    the package disappears, so its one module is imported
    from the parent under the new name
    """
    directory = root / package
    init = directory / "__init__.py"
    modules = [path for path in directory.glob("*.py") if path.name != "__init__.py"] if directory.is_dir() else []
    if not init.is_file() or len(modules) != 1:
        raise ValueError(f"Not a package holding one module: {package}")
    if any(child.is_dir() and child.name not in PRUNE for child in directory.iterdir()):
        raise ValueError(f"Package holds a subdirectory, so it is not one module: {package}")
    body = ast.parse(init.read_text(encoding="utf-8")).body
    docstring_only = len(body) == 1 and isinstance(body[0], ast.Expr)
    if body and not docstring_only:
        raise ValueError(f"__init__.py holds code; merge it into the module by hand: {package}")
    module = modules[0]
    old = module.relative_to(root).as_posix()
    moves = {old: target}
    pairs, _local = _pairs(moves, root)
    return Collapse(
        package=directory,
        module=module,
        init=init,
        pairs=pairs,
        dotted=_dotted_forms(old, target),
        imports=[
            CollapsedRename(
                ".".join(PurePosixPath(package).parts),
                module.stem,
                ".".join(PurePosixPath(target).parent.parts),
                PurePosixPath(target).stem,
            )
        ],
    )


def _collapse(
    package: str,
    target: str,
    dry_run: bool,
    root: Path = ROOT,
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> list[Path]:
    """Fold a one-module package into `target` and repoint every reference to it.

    only the excluded caches can remain, since the
    package held one module and nothing else
    """
    plan = _collapse_plan(package, target, root=root)
    if not dry_run:
        run = subprocess.run if runner is None else runner
        module = plan.module.relative_to(root).as_posix()
        tracked = run(
            ["git", "ls-files", "--error-unmatch", module], cwd=root, capture_output=True, text=True, check=False
        )
        if tracked.returncode == 0:
            run(["git", "mv", module, target], cwd=root, check=True)
            run(["git", "rm", "-q", plan.init.relative_to(root).as_posix()], cwd=root, check=True)
        else:
            plan.module.rename(root / target)
            plan.init.unlink()
        shutil.rmtree(plan.package, ignore_errors=True)
    return _rewrite_forms(plan.pairs, plan.dotted, dry_run=dry_run, root=root, collapsed=plan.imports)


def _leftovers(moves: dict[str, str], root: Path = ROOT) -> list[str]:
    """References that survived the rewrite, which a manual review then has to explain.

    a path is reported wherever it appears. A dotted name only as a whole name, so a longer module
      that merely contains it is not reported as a leftover
    """
    patterns = [
        (pair[0], False) for move, target in moves.items() for pair in _reference_forms(move, target, bare=False)
    ]
    patterns += [(old, True) for old, _new in _dotted_forms_all(moves)]
    found = []
    for path in _text_files(root):
        text = path.read_text(encoding="utf-8", errors="replace")
        for name, bounded in patterns:
            pattern = rf"(?<![\w.]){re.escape(name)}(?![\w])" if bounded else re.escape(name)
            if re.search(pattern, text):
                found.append(f"{path.relative_to(root).as_posix()}: {name}")
    return found


def _dotted_forms_all(moves: dict[str, str]) -> list[DottedPair]:
    """Every moved module's dotted form, for the leftover scan."""
    return [pair for old, new in moves.items() for pair in _dotted_forms(old, new)]


def _path_form_hits(moves: dict[str, str], root: Path) -> dict[str, int]:
    """References already written in the new spelling, counted by move.

    A preview can then say how much of the tree already resolves through an owner
    instead of a literal path.
    """
    hits: dict[str, int] = {}
    for path in _text_files(root):
        text = path.read_text(encoding="utf-8", errors="replace")
        for _old, new in moves.items():
            hits[new] = hits.get(new, 0) + text.count(new)
    return hits


def _form_breakdown(
    moves: dict[str, str], pairs: list[PathPair], dotted: list[DottedPair], collapsed: list[CollapsedRename], root: Path
) -> dict[str, int]:
    """Every reference form a move touches, including the ones the rewrite cannot repoint.

    A component key is the standing example: the folder moves but the key repoints by
    hand in the owner, so preview names it instead of silently omitting it from the count.
    """
    forms: dict[str, int] = {}
    paths = list(_text_files(root))
    texts = {path: path.read_text(encoding="utf-8", errors="replace") for path in paths}
    for _path, text in texts.items():
        for old, _new in pairs:
            forms[f"path {old}"] = forms.get(f"path {old}", 0) + text.count(old)
        for pair in dotted:
            forms[f"dotted {pair.old}"] = forms.get(f"dotted {pair.old}", 0) + text.count(pair.old)
        for form in collapsed:
            marker = f"from {form.old_package} import {form.old_name}"
            forms[f"collapsed {marker}"] = forms.get(f"collapsed {marker}", 0) + text.count(marker)
    for old, _new in moves.items():
        if "/" not in old:
            continue
        for text in texts.values():
            quoted = text.count(f'"{old}"') + text.count(f"'{old}'")
            forms[f"key {old}"] = forms.get(f"key {old}", 0) + quoted
            forms[f"join {old}"] = forms.get(f"join {old}", 0) + _join_hits(text, old)
    return {label: count for label, count in sorted(forms.items()) if count}


def _join_hits(text: str, old: str) -> int:
    """Segmented joins that spell the moved path segment by segment, which a plain text rewrite misses.

    Two shapes count: quote-joined literals (`"scripts" / "launchers" / ...`) and a config
    root followed by the moved path's segments (`SCRIPTS_DIR / "launchers" / ...`).
    """
    if "/" not in old:
        return 0
    parts = old.split("/")
    segments = r"\s*/\s*".join(rf"""["']{re.escape(part)}["']""" for part in parts)
    hits = len(re.findall(rf"(?<![\w/.-]){segments}", text))
    if len(parts) > 1:
        tail = r"\s*/\s*".join(rf"""["']{re.escape(part)}["']""" for part in parts[1:])
        hits += len(re.findall(rf"(?<![\w.])[\w.]+\s*(?:/\s*{tail})", text))
    return hits


def _preview_report(moves: dict[str, str], planned: Planned, collapsed: list[CollapsedRename], root: Path) -> None:
    """Print the full reference picture preview owes the reader, form by form."""
    pairs, local = _pairs(moves, root)
    dotted = _moved_forms(moves)
    breakdown = _form_breakdown(moves, pairs, dotted, collapsed, root)
    print(f"[PREVIEW] {sum(count for _path, count in planned)} rewritable reference(s) in {len(planned)} file(s)")
    if planned:
        print(
            render_table(
                [[path.relative_to(root).as_posix(), str(count)] for path, count in planned], ("file", "rewritable")
            )
        )
    if breakdown:
        print(render_table([[label, str(count)] for label, count in breakdown.items()], ("form", "hits")))
    shared = sorted({name for pairs_for_dir in local.values() for name, _new in pairs_for_dir})
    if shared:
        print("[SHARED-BASENAME] bare name(s) repointed only beside the moved file: " + ", ".join(shared))
    unscanned = _unscanned_hits(moves, root)
    if unscanned:
        print(render_table([[line] for line in unscanned], ("reference in an unscanned file",)))
    already = {new: count for new, count in _path_form_hits(moves, root).items() if count}
    if already:
        print(
            render_table(
                [[label, str(count)] for label, count in sorted(already.items())], ("already new spelling", "hits")
            )
        )


def _unscanned_hits(moves: dict[str, str], root: Path) -> list[str]:
    """Files the text scan never reads that still spell a moved path, with their suffix."""
    found = []
    for folder, subfolders, files in os.walk(root):
        subfolders[:] = [name for name in subfolders if name not in UNSCANNED_PRUNE]
        for name in files:
            path = Path(folder) / name
            if path.suffix.lower() not in UNSCANNED_SUFFIXES:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for old in moves:
                if old in text:
                    found.append(f"{path.relative_to(root).as_posix()} ({path.suffix.lower()}): {old}")
    return found


def _parse_collapses(values: list[str]) -> list[tuple[str, str]]:
    """PACKAGE=MODULE.py pairs. The target names the module the collapsed package becomes."""
    collapses: list[tuple[str, str]] = []
    for value in values:
        package, separator, target = value.partition("=")
        if not separator or not package or not target.endswith(".py"):
            raise ValueError(f"Expected PACKAGE=MODULE.py, got {value!r}")
        collapses.append((package, target))
    return collapses


def main(argv: list[str] | None = None, *, root: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--move", action="append", default=[], metavar="OLD=NEW", help="Repo-relative path mapping")
    parser.add_argument(
        "--collapse",
        action="append",
        default=[],
        metavar="PACKAGE=MODULE.py",
        help="Fold a package holding one module into that module path, deleting its __init__.py",
    )
    parser.add_argument("--apply", action="store_true", help="Move the paths and rewrite. Without it, preview only.")
    parser.add_argument("--dry-run", action="store_true", help="Preview only, which is the default. Kept for habit.")
    consent.flag(parser)
    args = parser.parse_args(argv)
    try:
        moves = _parse_moves(args.move)
        collapses = _parse_collapses(args.collapse)
    except ValueError as error:
        parser.error(str(error))
    if not moves and not collapses:
        parser.error("Provide at least one --move OLD_PATH=NEW_PATH or --collapse PACKAGE=MODULE.py")

    base = ROOT if root is None else root
    planned = _preview(moves, root=base)
    collapsed_renames: list[CollapsedRename] = []
    for package, target in collapses:
        try:
            plan = _collapse_plan(package, target, root=base)
        except ValueError as error:
            parser.error(str(error))
        planned += _plan_forms(plan.pairs, plan.dotted, root=base, collapsed=plan.imports)
        collapsed_renames += plan.imports
    print(f"[SCAN] {len(list(_text_files(base)))} text file(s) under {base}")
    _preview_report(moves, planned, collapsed_renames, base)
    if not args.apply or args.dry_run:
        print(f"[NEXT] re-run with --apply and {consent.FLAG} to move and rewrite")
        return 0
    summary = f"Move {len(moves)} path(s), collapse {len(collapses)} package(s) and rewrite {len(planned)} file(s)"
    if not consent.confirm(summary, args.yes):
        return 1

    _move_paths(moves, dry_run=False, root=base)
    for package, target in collapses:
        _collapse(package, target, dry_run=False, root=base)
    changed = _rewrite_references(moves, dry_run=False, root=base)
    print(f"[OK] moved {len(moves)} path(s), collapsed {len(collapses)}, updated {len(changed)} file(s)")
    remaining = _leftovers(moves, root=base)
    if remaining:
        print(render_table([[line] for line in remaining], ("reference outside the rewrite",)))
    return int(bool(remaining))


if __name__ == "__main__":
    sys.exit(main())
