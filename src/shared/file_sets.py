"""The file sets the review checks read, from one listing mechanism."""

import contextlib
import subprocess
from collections.abc import Callable, Collection
from pathlib import Path

from src.config import project_config as project_cfg

EXCLUDED = {
    ".git",
    ".venv",
    "node_modules",
    "__pycache__",
    "state",
    "output",
    "old",
    "retired",
    "parked",
    "comfyui-archive",
}

TEXT_SUFFIXES = {
    ".bat",
    ".cfg",
    ".cjs",
    ".css",
    ".csv",
    ".html",
    ".ini",
    ".jinja",
    ".js",
    ".json",
    ".kcpps",
    ".md",
    ".ps1",
    ".py",
    ".sh",
    ".toml",
    ".ts",
    ".txt",
    ".yaml",
    ".yml",
}


class GitError(RuntimeError):
    """A git command failed, so there is no answer rather than an empty one."""


class NoUpstreamError(RuntimeError):
    """This branch has no upstream ref, so there is nothing to compare against."""


TEST_CASE_PREFIX = project_cfg.TEST_CASES_DIR.relative_to(project_cfg.BASE_DIR).as_posix() + "/"


def is_test_case(relative: str) -> bool:
    """Whether a repository-relative path belongs to the test cases tree."""
    return relative.startswith(TEST_CASE_PREFIX)


def git_root() -> Path:
    """The repository root git reports, which a text check resolves its paths against."""
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True)
    return Path(top.stdout.strip())


GitRunner = Callable[..., subprocess.CompletedProcess[bytes]]


def git_run(
    *args: str, root: Path | None = None, input: bytes | None = None, run: GitRunner | None = None
) -> subprocess.CompletedProcess[bytes]:
    """Run one git command, raising `GitError` with the command name and stderr on failure."""
    base = project_cfg.BASE_DIR if root is None else root
    runner = subprocess.run if run is None else run
    result = runner(["git", "-C", str(base), *args], input=input, capture_output=True, check=False)
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip() or f"exit {result.returncode}"
        raise GitError(f"git {' '.join(args)}: {detail}")
    return result


def git_text(*args: str, root: Path | None = None, run: GitRunner | None = None) -> str:
    """The command's stdout, raising `GitError` when git fails.

    The bytes are decoded as UTF-8 here rather than by the locale, because `git show` returns file
    content. A source file with an accented name or letter is not decodable by every console codec.
    A reader thread that raises leaves the caller with None instead of text.
    """
    return git_run(*args, root=root, run=run).stdout.decode("utf-8", errors="replace")


def git_text_or_none(*args: str, root: Path | None = None, run: GitRunner | None = None) -> str | None:
    """The command's stdout, or None when git fails. Callers read that as no evidence."""
    try:
        return git_text(*args, root=root, run=run)
    except GitError:
        return None


def _git_ls_files(root: Path | None = None) -> list[str]:
    """Every path git lists under `root`, whatever its type. The one listing every set reads.

    Raises `GitError` when git fails, because a broken read is not the same answer as an empty one
    `tracked_files` reads that failure as an empty list.
    """
    result = git_run("ls-files", "-z", root=root)
    return [name for name in result.stdout.decode("utf-8", errors="replace").split("\0") if name]


git_ls_files = _git_ls_files


_CACHE: dict[str, object] = {}


def cached() -> contextlib.AbstractContextManager[None]:
    """Hold the listing and file text for one run, then drop them.

    The single-owner callers are the gate and a tool that walks the tree once. A long-lived process
    that expects fresh reads must not be inside this block when it writes.
    """
    return _Held()


class _Held:
    def __enter__(self) -> None:
        _CACHE.clear()
        _CACHE["enabled"] = True

    def __exit__(self, *exc_info: object) -> None:
        _CACHE.clear()


def read_text(path: Path, encoding: str = "utf-8", errors: str = "replace") -> str:
    """A file's text, read once per run when the caller is inside `cached()`.

    The encoding and error mode are part of the key: a reader that strips a BOM and one that replaces
    undecodable bytes must not share an entry.
    """
    key = f"text:{encoding}:{errors}:{path}"
    held = _CACHE.get(key)
    if isinstance(held, str):
        return held
    text = path.read_text(encoding=encoding, errors=errors)
    if _CACHE.get("enabled"):
        _CACHE[key] = text
    return text


def tracked_files(lister: Callable[[], list[str]] | None = None, *, base_dir: Path | None = None) -> list[Path]:
    """Every file Git tracks, whatever its type. Placement rules read this list."""
    held = _CACHE.get("tracked")
    if isinstance(held, list):
        return list(held)
    try:
        names = _git_ls_files() if lister is None else lister()
    except GitError:
        names = []
    root = project_cfg.BASE_DIR if base_dir is None else base_dir
    paths = [root / name for name in names]
    if _CACHE.get("enabled"):
        _CACHE["tracked"] = paths
    return list(paths)


def files_under(
    root: Path, suffixes: set[str] | frozenset[str], excluded: set[str] | frozenset[str] = EXCLUDED
) -> list[Path]:
    """Files under one root with the given suffixes, skipping links and excluded folders."""
    files: list[Path] = []
    pending = [root]
    while pending:
        directory = pending.pop()
        for path in directory.iterdir():
            if path.is_junction() or path.is_symlink():
                continue
            if path.is_dir() and path.name not in excluded:
                pending.append(path)
            elif path.is_file() and path.suffix in suffixes:
                files.append(path)
    return files


def maintained_files(
    base_dir: Path | None = None, *, src_dir: Path | None = None, batch_dirs: tuple[Path, ...] | None = None
) -> list[Path]:
    """Every Python, Markdown and batch source the checks read, parked trees excluded.

    root documents are included so document
    placement can reject them
    """
    held = _CACHE.get("maintained")
    if isinstance(held, list):
        return list(held)
    base = project_cfg.BASE_DIR if base_dir is None else base_dir
    source = project_cfg.SRC_DIR if src_dir is None else src_dir
    batches = project_cfg.BATCH_DIRS if batch_dirs is None else batch_dirs
    files = sorted(base.glob("*.md"))
    for root in (source, *batches, base / "docs", base / ".agents"):
        files.extend(files_under(root, {".py", ".md", ".bat"}))
    files.sort()
    if _CACHE.get("enabled"):
        _CACHE["maintained"] = files
    return list(files)


def is_text(path: str) -> bool:
    """Whether this path is text we write. Generated evidence is ignored by git, not by suffix."""
    return Path(path).suffix.lower() in TEXT_SUFFIXES


def tracked_text_files(
    root: Path, skip: Collection[str] = frozenset(), *, lister: Callable[[Path], list[str]] | None = None
) -> list[str]:
    """Every tracked file whose content is text we write, minus the check's own fixtures.

    a deletion is still in the index until it is
    committed. Skip files the tree no longer has
    """
    names = _git_ls_files(root) if lister is None else lister(root)
    return [path for path in names if is_text(path) and path not in skip and (root / path).is_file()]


def _upstream_known(root: Path | None = None, *, git: Callable[..., str] | None = None) -> bool:
    """Whether this branch has an upstream ref, which an empty change set cannot tell you."""
    if git is not None:
        try:
            return bool((git("rev-parse", "--abbrev-ref", "@{upstream}", root=root) or "").strip())
        except GitError:
            return False
    return bool((git_text_or_none("rev-parse", "--abbrev-ref", "@{upstream}", root=root) or "").strip())


def changed_since_head(root: Path | None = None, *, git: Callable[..., str] | None = None) -> list[str]:
    """Every path the working tree or the index has changed against `HEAD`. A rename gives both sides."""
    reader = git_text if git is None else git
    paths: list[str] = []
    for line in reader("status", "--porcelain", root=root).splitlines():
        body = line[3:].strip().strip('"')
        if body:
            paths.extend(part.strip().strip('"') for part in body.split(" -> "))
    return sorted(set(paths))


def staged_since_head(root: Path | None = None, *, git: Callable[..., str] | None = None) -> list[str]:
    """Every path the index holds differently from `HEAD`: exactly what the next commit records.

    Read from the index rather than the working tree, so an edit that was never staged cannot widen the
    set. `--no-renames` reports a rename as an addition plus a deletion, and the deletion is what tells
    the caller to run everything.
    """
    reader = git_text if git is None else git
    listed = reader("diff", "--cached", "--name-only", "--no-renames", root=root)
    return sorted({line.strip() for line in listed.splitlines() if line.strip()})


def changed_since_commit(ref: str, root: Path | None = None, *, git: Callable[..., str] | None = None) -> list[str]:
    """Every path changed between one commit and the current tree, renames split."""
    reader = git_text if git is None else git
    paths = changed_since_head(root, git=git)
    listed = reader("diff", "--name-only", "--no-renames", ref, "HEAD", root=root)
    paths.extend(line.strip() for line in listed.splitlines() if line.strip())
    return sorted(set(paths))


def changed_since_upstream(root: Path | None = None, *, git: Callable[..., str] | None = None) -> list[str]:
    """Every unreviewed path: the working tree against `HEAD`, plus commits the upstream lacks.

    Raises NoUpstreamError when the branch has none, which is a different answer from an empty list.
    """
    if not _upstream_known(root, git=git):
        raise NoUpstreamError
    reader = git_text if git is None else git
    paths = changed_since_head(root, git=git)
    paths.extend(
        path for path in reader("diff", "--name-only", "@{upstream}...HEAD", root=root).splitlines() if path.strip()
    )
    return sorted(set(paths))


def unpushed_commits(root: Path | None = None, *, read_text: Callable[..., str | None] | None = None) -> list[str]:
    """The commits upstream lacks, oldest first. Empty when git cannot name a range."""
    reader = git_text_or_none if read_text is None else read_text
    text = reader("rev-list", "--reverse", "@{upstream}..HEAD", root=root) or ""
    return [line.strip() for line in text.splitlines() if line.strip()]


def commit_tree(sha: str, root: Path | None = None, *, read_text: Callable[..., str | None] | None = None) -> str:
    """The tree one commit records."""
    reader = git_text_or_none if read_text is None else read_text
    return (reader("rev-parse", f"{sha}^{{tree}}", root=root) or "").strip()


def commit_paths(
    sha: str, root: Path | None = None, *, read_text: Callable[..., str | None] | None = None
) -> list[str]:
    """The paths one commit changes against its first parent, renames split."""
    reader = git_text_or_none if read_text is None else read_text
    parent = (reader("rev-parse", f"{sha}^", root=root) or "").strip()
    if parent:
        text = reader("diff", "--name-only", "--no-renames", parent, sha, root=root) or ""
    else:
        text = (
            reader("diff-tree", "--no-commit-id", "--name-only", "--no-renames", "-r", "--root", sha, root=root) or ""
        )
    return sorted({line.strip() for line in text.splitlines() if line.strip()})
