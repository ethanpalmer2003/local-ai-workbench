"""Generic MCP server definitions shared by every harness that supports MCP.

Graphify and qmd are repository tools, so every harness receives the same command, arguments,
working directory and environment instead of a per-harness copy that can drift or go stale.
"""

from dataclasses import dataclass
from typing import Any

from scripts.config import project_config as project_cfg


@dataclass(frozen=True)
class McpServer:
    """One stdio MCP server with the paths and environment every harness needs."""

    name: str
    command: str
    args: tuple[str, ...]
    env: tuple[tuple[str, str], ...] = ()
    cwd: str = ""

    def as_dict(self) -> dict[str, Any]:
        """JSON-friendly stdio configuration for harness config files."""
        result: dict[str, Any] = {"command": self.command, "args": list(self.args), "cwd": self.cwd}
        if self.env:
            result["env"] = dict(self.env)
        return result


def servers() -> dict[str, McpServer]:
    """The MCP servers available in this checkout: graphify and qmd when their tools exist."""
    found: dict[str, McpServer] = {}
    graph = project_cfg.GRAPHIFY_GRAPH
    if project_cfg.GRAPHIFY_PYTHON.is_file() and graph.is_file():
        found["graphify"] = McpServer(
            name="graphify",
            command=project_cfg.GRAPHIFY_PYTHON.as_posix(),
            args=("-m", "graphify.serve", graph.as_posix()),
            cwd=project_cfg.BASE_DIR.as_posix(),
        )
    bun = project_cfg.TOOL_BIN_DIR / project_cfg.exe_name("bun")
    if bun.is_file() and project_cfg.QMD_ENTRY.is_file():
        found["qmd"] = McpServer(
            name="qmd",
            command=bun.as_posix(),
            args=(project_cfg.QMD_ENTRY.as_posix(), "mcp"),
            env=(
                ("QMD_TRUST_LOCAL_CONFIG", "1"),
                ("XDG_CACHE_HOME", project_cfg.QMD_CACHE_HOME.as_posix()),
                ("BUN_INSTALL", project_cfg.TOOL_BUN_DIR.as_posix()),
                ("BUN_INSTALL_CACHE_DIR", project_cfg.TOOL_BUN_CACHE_DIR.as_posix()),
                ("BUN_RUNTIME_TRANSPILER_CACHE_PATH", project_cfg.TOOL_BUN_TRANSPILER_DIR.as_posix()),
            ),
            cwd=project_cfg.BASE_DIR.as_posix(),
        )
    return found
