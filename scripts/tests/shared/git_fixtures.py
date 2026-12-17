"""Git text fakes shared by stamp and gate-reuse tests."""

from collections.abc import Callable

CommitSpec = tuple[str, str, list[str]]


def git_answer(commits: list[CommitSpec], head_tree: str = "") -> Callable[..., str]:
    """A git text fake that answers revision, tree and diff queries from a commit list."""

    def answer(*args: str, **_: object) -> str:
        if args[:2] == ("rev-list", "--reverse"):
            return "\n".join(sha for sha, _tree, _paths in commits)
        if args[0] == "rev-parse" and args[1] == "HEAD^{tree}":
            return head_tree or (commits[-1][1] if commits else "")
        if args[0] == "rev-parse" and args[1].endswith("^{tree}"):
            return next((tree for sha, tree, _paths in commits if f"{sha}^{{tree}}" == args[1]), "")
        if args[0] == "rev-parse" and args[1].endswith("^"):
            return "parent"
        if args[0] == "diff":
            return "\n".join(next((paths for sha, _tree, paths in commits if sha == args[-1]), []))
        return ""

    return answer
