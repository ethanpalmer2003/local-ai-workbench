"""One revision's copy of a change set, read in one git call for the whole set."""

from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import GitRunner, git_run, git_text_or_none


def committed_paths(root: Path | None = None) -> list[str]:
    """The paths HEAD's commit touched, which is what a post-commit hook has to judge."""
    lines = (git_text_or_none("show", "--name-only", "--pretty=format:", "HEAD", root=root) or "").splitlines()
    return sorted({line.strip() for line in lines if line.strip()})


def upstream_texts(paths: list[str], root: Path | None = None, *, run: GitRunner | None = None) -> dict[str, str]:
    """The upstream copy of each path's text, which the push stage compares the working tree against."""
    return _revision_texts("@{upstream}:", paths, root, run=run)


def head_texts(paths: list[str], root: Path | None = None, *, run: GitRunner | None = None) -> dict[str, str]:
    """The `HEAD` copy of each path's text, which the commit stage compares the index against."""
    return _revision_texts("HEAD:", paths, root, run=run)


def index_texts(paths: list[str], root: Path | None = None, *, run: GitRunner | None = None) -> dict[str, str]:
    """The staged copy of each path's text, which is what the next commit records."""
    return _revision_texts(":", paths, root, run=run)


def _revision_texts(
    prefix: str, paths: list[str], root: Path | None = None, *, run: GitRunner | None = None
) -> dict[str, str]:
    """The `prefix` copy of each path's text, from one `git cat-file --batch` call.

    One process answers the whole change set: a `git show` per path costs about 56 ms on this machine,
    which is 28 s over a 500-path rebase. A path git cannot answer for is absent from the result, so a
    caller reads a missing key as a real change. The command's own failure raises `GitError` instead, so
    a broken read is not mistaken for five hundred edits.
    """
    if not paths:
        return {}
    base = project_cfg.BASE_DIR if root is None else root
    request = "".join(f"{prefix}{path}\n" for path in paths).encode()
    result = git_run("cat-file", "--batch", input=request, root=base, run=run)
    return _split_batch(result.stdout, paths)


def _split_batch(payload: bytes, paths: list[str]) -> dict[str, str]:
    """Decode `cat-file --batch` output, one header line per path followed by that many bytes.

    A found object's header is `<oid> <type> <size>`. A path git cannot answer for gets its own spec back
    with ` missing` appended, which is how a deleted or untracked path arrives.
    """
    texts: dict[str, str] = {}
    position = 0
    for path in paths:
        end = payload.index(b"\n", position)
        header = payload[position:end].split()
        position = end + 1
        if header[-1] == b"missing":
            continue
        size = int(header[-1])
        texts[path] = payload[position : position + size].decode("utf-8", errors="replace")
        position += size + 1
    return texts
