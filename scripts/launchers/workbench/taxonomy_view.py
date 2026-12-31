"""Taxonomy tab payload: purpose tree, defaults, framework states, harnesses and tool groups."""

from scripts.config.shared import framework_taxonomy as taxonomy
from scripts.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from scripts.download.frameworks import framework_catalog
from scripts.shared.platform.selection import TARGET

STATE_ORDER = {"default": 0, "active": 1, "inactive": 2}


def _state_rank(state: str) -> int:
    return STATE_ORDER.get(state, len(STATE_ORDER))


def _tool_rows(group: str) -> list[dict[str, object]]:
    rows: dict[str, dict[str, object]] = {}
    for tool in framework_catalog.TOOLS:
        if group not in taxonomy.tool_groups(tool.name):
            continue
        row = rows.setdefault(tool.name, {"name": tool.name, "in_use": False, "reason": ""})
        row["in_use"] = row["in_use"] or tool.in_use
        row["reason"] = row["reason"] or (tool.deferred_reason or "")
    return [rows[name] for name in sorted(rows)]


def _tree_rows() -> list[dict[str, object]]:
    tree: list[dict[str, object]] = []
    for parent, title, leaves in taxonomy.PURPOSE_TREE:
        children = [
            {
                "id": leaf,
                "title": taxonomy.PURPOSE_TITLES[leaf],
                "default": DEFAULT_FRAMEWORKS[leaf] or "",
                "frameworks": sorted(
                    [
                        {"id": framework.id, "state": framework_catalog.framework_state(framework.id, leaf, TARGET)}
                        for framework in taxonomy.FRAMEWORKS
                        if leaf in framework.purposes
                    ],
                    key=lambda row: (_state_rank(str(row["state"])), str(row["id"])),
                ),
            }
            for leaf in leaves
        ]
        tree.append({"id": parent, "title": title, "children": children})
    return tree


def _framework_rows() -> list[dict[str, object]]:
    active = framework_catalog.active_service_ids()
    rows = [
        {
            "id": framework.id,
            "active": framework.id in active,
            "purposes": list(framework.purposes),
            "tools": list(framework.tools),
            "states": {
                purpose: framework_catalog.framework_state(framework.id, purpose, TARGET)
                for purpose in framework.purposes
            },
        }
        for framework in taxonomy.FRAMEWORKS
    ]
    return sorted(
        rows, key=lambda row: (min((_state_rank(state) for state in row["states"].values()), default=3), str(row["id"]))
    )


def _group_rows() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for group, title in taxonomy.GROUPS:
        parent_title = next((title for parent, title, leaves in taxonomy.PURPOSE_TREE if group in leaves), "")
        rows.append({"id": group, "title": title, "parent": parent_title, "tools": _tool_rows(group)})
    return rows


def payload() -> dict[str, object]:
    """Everything the Taxonomy tab draws, built from the one taxonomy and the catalog."""
    return {
        "target": TARGET,
        "tree": _tree_rows(),
        "frameworks": _framework_rows(),
        "harnesses": [
            {"id": harness, "tool": tool, "active": harness in framework_catalog.active_harness_ids()}
            for harness, tool in taxonomy.HARNESSES.items()
        ],
        "groups": _group_rows(),
        "skipped": [
            {"name": tool.name, "reason": tool.deferred_reason or ""}
            for tool in framework_catalog.TOOLS
            if not tool.in_use
        ],
        "known_inactive": dict(taxonomy.KNOWN_INACTIVE_DEFAULTS.get(TARGET, {})),
    }
