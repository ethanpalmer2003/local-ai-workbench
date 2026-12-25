"""HRX source tool entries shared by updates and the fix registry."""

from scripts.download.frameworks.update_types import ReleaseType, ToolSpec


def hrx_tools() -> tuple[ToolSpec, ...]:
    """A source update is incomplete until the tree is compiled, so the kind is the build."""
    return (
        ToolSpec(
            "llamacpp/additions/hrx/llama.cpp",
            "",
            ReleaseType.SOURCE,
            repo="AMD-Ecosystem/llama.cpp",
            branch="hrx-graph-develop-v2",
            rebuild_required=True,
        ),
        ToolSpec(
            "llamacpp/additions/hrx/hrx-system", "", ReleaseType.SOURCE, repo="ROCm/hrx-system", rebuild_required=True
        ),
        ToolSpec(
            "llamacpp/additions/hrx/rocm-systems",
            "",
            ReleaseType.SOURCE,
            repo="ROCm/rocm-systems",
            branch="develop",
            rebuild_required=True,
        ),
    )
