"""Find files by suffix under the repository's known roots, without walking the whole data tree.

`python -m scripts.review.audit.locate_files .gguf` answers "where are the weights" in a bounded depth, so no
caller needs a recursive scan of `data/` or `frameworks/`.
`--max-files N` removes the depth limit, counts the target roots, and fails above `N` files with the count.
deep enough for the Hugging Face cache layout (root/models--owner--repo/snapshots/<rev>/file)
the roots that hold installs and weights, in the order a caller usually wants them
"""

import argparse
import os
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.io.paths import display_path

DEFAULT_DEPTH = 4
KNOWN_ROOTS = (
    *sorted(
        {
            project_cfg.component(key).models_dir
            for key in project_cfg.COMPONENTS
            if "models" in project_cfg.component(key).declared_mirrors
        }
    ),
    project_cfg.FRAMEWORKS_DIR,
)


class FileLimitError(Exception):
    """The target roots hold more files than the requested file budget allows."""

    def __init__(self, limit: int, count: int, roots: Sequence[Path] = ()) -> None:
        self.limit = limit
        self.count = count
        self.roots = tuple(roots)
        super().__init__(f"{count} files exceed the limit of {limit}")


def _walk(root: Path, suffixes: tuple[str, ...], depth: int | None) -> list[Path]:
    """Collect matching files below `root`. A directory at the depth limit is not entered."""
    if depth is not None and depth <= 0:
        return []
    found: list[Path] = []
    for entry in root.iterdir():
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            found.extend(_walk(entry, suffixes, None if depth is None else depth - 1))
        elif entry.name.lower().endswith(suffixes):
            found.append(entry)
    return found


def _scan_files(roots: Iterable[Path], suffixes: tuple[str, ...], max_files: int) -> list[Path]:
    """Count every visible file under `roots`, keeping suffix matches only while the budget holds."""
    root_list = list(roots)
    matches: list[Path] = []
    count = 0
    over_limit = False
    for root in root_list:
        if not root.is_dir():
            continue
        for directory, folders, files in os.walk(root):
            folders[:] = [name for name in folders if not name.startswith(".")]
            for name in files:
                if name.startswith("."):
                    continue
                count += 1
                if count == max_files + 1:
                    matches.clear()
                    over_limit = True
                elif not over_limit and name.lower().endswith(suffixes):
                    matches.append(Path(directory) / name)
    if over_limit:
        raise FileLimitError(max_files, count, root_list)
    return sorted(matches)


def _locate(
    suffixes: Sequence[str],
    roots: Iterable[Path] = KNOWN_ROOTS,
    *,
    depth: int | None = None,
    max_files: int | None = None,
) -> list[Path]:
    """Find suffix matches by depth or by a whole-target file budget."""
    if depth is not None and max_files is not None:
        raise ValueError("choose either depth or max_files")
    if depth is None and max_files is None:
        depth = DEFAULT_DEPTH
    if max_files is not None and max_files < 1:
        raise ValueError("max_files must be at least 1")
    wanted = tuple(suffix.lower() for suffix in suffixes)
    if max_files is not None:
        return _scan_files(roots, wanted, max_files)
    found: list[Path] = []
    for root in roots:
        if root.is_dir():
            found.extend(_walk(root, wanted, depth))
    return sorted(found)


_search = _locate


def main(arguments: Sequence[str] | None = None, *, locator: Callable[..., list[Path]] | None = None) -> int:
    """Print one matching path per line. Exit 1 when nothing matches or the file budget is exceeded."""
    parser = argparse.ArgumentParser(description="List files by suffix under the known roots.")
    parser.add_argument("suffixes", nargs="+", help="file suffixes such as .gguf or .safetensors")
    bounds = parser.add_mutually_exclusive_group()
    bounds.add_argument("--depth", type=int, help=f"levels to descend, default {DEFAULT_DEPTH}")
    bounds.add_argument(
        "--max-files", type=int, help="fail above N files in the target roots, reporting the count, with no depth limit"
    )
    options = parser.parse_args(arguments)
    if options.depth is not None and options.depth < 0:
        parser.error("--depth must be zero or more")
    if options.max_files is not None and options.max_files < 1:
        parser.error("--max-files must be at least 1")
    depth = options.depth
    if depth is None and options.max_files is None:
        depth = DEFAULT_DEPTH
    try:
        if locator is None:
            matches = _search(options.suffixes, depth=depth, max_files=options.max_files)
        else:
            matches = locator(options.suffixes, depth=depth, max_files=options.max_files)
    except FileLimitError as error:
        searched = error.roots or KNOWN_ROOTS
        roots_text = ", ".join(display_path(root) for root in searched)
        print(f"[FAIL] too_many_files limit={error.limit} files={error.count} roots={roots_text}")
        print("[NEXT] raise --max-files or use --depth")
        return 1
    for path in matches:
        try:
            size = path.stat().st_size / 1_000_000
        except OSError:
            size = 0.0
        print(f"[INFO] {path}  {size:.0f} MB")
    if not matches:
        roots = ", ".join(str(root) for root in KNOWN_ROOTS)
        print(f"[INFO] no file under {roots} ends with {', '.join(options.suffixes)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
