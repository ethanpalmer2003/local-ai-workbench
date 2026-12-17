"""Find files by suffix under the repository's known roots, without walking the whole data tree.

`python -m scripts.review.audit.locate_files .gguf` answers "where are the weights" in a bounded depth, so no
caller needs a recursive scan of `data/` or `frameworks/`.
`--max-files N` replaces the depth limit with a cap on files inspected, so a deep tree with few files is reachable.
deep enough for the Hugging Face cache layout (root/models--owner--repo/snapshots/<rev>/file)
the roots that hold installs and weights, in the order a caller usually wants them
"""

import argparse
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg

DEFAULT_DEPTH = 4
KNOWN_ROOTS = (project_cfg.HF_MODELS_DIR, project_cfg.FRAMEWORKS_DIR)


@dataclass
class _Scan:
    """How many files one search inspected and whether its budget stopped the walk early."""

    max_files: int | None
    files: int = 0
    truncated: bool = False


def _walk(root: Path, suffixes: tuple[str, ...], depth: int | None, scan: _Scan) -> list[Path]:
    """Collect matching files below `root`. A directory at the depth limit is not entered."""
    if depth is not None and depth <= 0:
        return []
    found: list[Path] = []
    for entry in root.iterdir():
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            found.extend(_walk(entry, suffixes, None if depth is None else depth - 1, scan))
            if scan.truncated:
                break
        else:
            if scan.max_files is not None and scan.files >= scan.max_files:
                scan.truncated = True
                break
            scan.files += 1
            if entry.name.lower().endswith(suffixes):
                found.append(entry)
    return found


def _search(
    suffixes: Sequence[str],
    roots: Iterable[Path] = KNOWN_ROOTS,
    *,
    depth: int | None = None,
    max_files: int | None = None,
) -> tuple[list[Path], _Scan]:
    """Find suffix matches by depth or file budget, and report whether the budget truncated the scan."""
    if depth is not None and max_files is not None:
        raise ValueError("choose either depth or max_files")
    if depth is None and max_files is None:
        depth = DEFAULT_DEPTH
    if max_files is not None and max_files < 1:
        raise ValueError("max_files must be at least 1")
    wanted = tuple(suffix.lower() for suffix in suffixes)
    scan = _Scan(max_files=max_files)
    found: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        found.extend(_walk(root, wanted, depth, scan))
        if scan.truncated:
            break
    return sorted(found), scan


def _locate(
    suffixes: Sequence[str],
    roots: Iterable[Path] = KNOWN_ROOTS,
    *,
    depth: int | None = None,
    max_files: int | None = None,
) -> list[Path]:
    """Return matching files bounded by depth or by inspected-file count."""
    return _search(suffixes, roots, depth=depth, max_files=max_files)[0]


def main(arguments: Sequence[str] | None = None, *, locator: Callable[..., list[Path]] | None = None) -> int:
    """Print one matching path per line. Exit 1 when nothing matches."""
    parser = argparse.ArgumentParser(description="List files by suffix under the known roots.")
    parser.add_argument("suffixes", nargs="+", help="file suffixes such as .gguf or .safetensors")
    bounds = parser.add_mutually_exclusive_group()
    bounds.add_argument("--depth", type=int, help=f"levels to descend, default {DEFAULT_DEPTH}")
    bounds.add_argument("--max-files", type=int, help="inspect at most N files with no depth limit")
    options = parser.parse_args(arguments)
    if options.depth is not None and options.depth < 0:
        parser.error("--depth must be zero or more")
    if options.max_files is not None and options.max_files < 1:
        parser.error("--max-files must be at least 1")
    depth = options.depth
    if depth is None and options.max_files is None:
        depth = DEFAULT_DEPTH
    if locator is None:
        matches, scan = _search(options.suffixes, depth=depth, max_files=options.max_files)
    else:
        matches = locator(options.suffixes, depth=depth, max_files=options.max_files)
        scan = None
    if scan is not None and scan.truncated:
        print(f"[WARN] scan_limit reached files={scan.files} results=incomplete")
        print("[NEXT] narrow the suffix or raise --max-files")
    for path in matches:
        try:
            size = path.stat().st_size / 1_000_000
        except OSError:
            size = 0.0
        print(f"[INFO] {path}  {size:.0f} MB")
    if not matches:
        if scan is not None and scan.truncated:
            print(f"[INFO] no matching file before limit files={scan.files}")
        else:
            roots = ", ".join(str(root) for root in KNOWN_ROOTS)
            print(f"[INFO] no file under {roots} ends with {', '.join(options.suffixes)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
