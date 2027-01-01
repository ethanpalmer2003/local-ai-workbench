"""The small record the ComfyUI video benchmark returns from its launch step."""

from typing import Any, NamedTuple


class LaunchPlan(NamedTuple):
    """The command, graph and metadata a launch needs, plus its overrides."""

    command: list[str]
    graph: dict[str, Any]
    metadata: dict[str, Any]
    overrides: dict[str, str]
