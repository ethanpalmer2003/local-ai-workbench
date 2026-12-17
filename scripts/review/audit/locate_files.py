"""Find files by suffix under the repository's known roots, without walking the whole data tree.

`python -m scripts.review.audit.locate_files .gguf` answers "where are the weights" in a bounded depth, so no
caller needs a recursive scan of `data/` or `frameworks/`.
`--max-files N` removes the depth limit and fails when the roots hold more than `N` files.
deep enough for the Hugging Face cache layout (root/models--owner--repo/snapshots/<rev>/file)
the roots that hold installs and weights, in the order a caller usually wants them
"""

import argparse
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from scripts.config import project_config as project_cfg

DEFAULT_DEPTH = 4
KNOWN_ROOTS = (project_cfg.HF_MODELS_DIR, project_cfg.FRAMEWORKS_DIR)


class FileLimitError(Exception):
    """The target roots hold more files than the requested file budget allows."""

    def __init__(self, limit: int, count: int) -> None:
        self.limit = limit
        self.count = count
        super().__init__(f"more than {limit} files")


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


def _all_files(roots: Iterable[Path], max_files: int) -> list[Path]:
    """Collect every visible file under `roots`, raising as soon as the budget is exceeded."""
    files: list[Path] = []
    stack = [root for root in reversed(list(roots)) if root.is_dir()]
    while stack:
        for entry in stack.pop().iterdir():
            if entry.name.startswith("."):
                continue
            if entry.is_dir():
                stack.append(entry)
            else:
                if len(files) >= max_files:
                    raise FileLimitError(max_files, max_files + 1)
                files.append(entry)
    return files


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
        return sorted(path for path in _all_files(roots, max_files) if path.name.lower().endswith(wanted))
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
    bounds.add_argument("--max-files", type=int, help="fail when the roots hold more than N files, with no depth limit")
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
        print(f"[FAIL] too_many_files limit={error.limit} counted=at_least_{error.count}")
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
