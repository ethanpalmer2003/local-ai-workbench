"""Taxonomy tab payload: purpose tree, defaults, framework states, harnesses and tool groups for both targets."""

from scripts.config.shared import framework_taxonomy as taxonomy
from scripts.download.frameworks import framework_catalog

STATE_ORDER = {"default": 0, "active": 1, "inactive": 2}


def _state_rank(state: str) -> int:
    return STATE_ORDER.get(state, len(STATE_ORDER))


def _best_rank(states: dict[str, str]) -> int:
    return min((_state_rank(state) for state in states.values()), default=len(STATE_ORDER))


def _tool_rows(group: str, targets: list[str]) -> list[dict[str, object]]:
    rows: dict[str, dict[str, object]] = {}
    for tool in framework_catalog.TOOLS:
        if group not in taxonomy.tool_groups(tool.name):
            continue
        row = rows.setdefault(
            tool.name,
            {
                "name": tool.name,
                "in_use": dict.fromkeys(targets, False),
                "reason": dict.fromkeys(targets, ""),
            },
        )
        for target in targets:
            row["in_use"][target] = bool(row["in_use"][target]) or framework_catalog.tool_in_use(tool, target)
            reason = framework_catalog.tool_deferred_reason(tool, target)
            if reason and not row["reason"][target]:
                row["reason"][target] = reason
    return [rows[name] for name in sorted(rows)]


def _tree_rows(targets: list[str]) -> list[dict[str, object]]:
    tree: list[dict[str, object]] = []
    for parent, title, leaves in taxonomy.PURPOSE_TREE:
        children = []
        for leaf in leaves:
            frameworks = [
                {
                    "id": framework.id,
                    "states": {
                        target: framework_catalog.framework_state(framework.id, leaf, target) for target in targets
                    },
                }
                for framework in taxonomy.FRAMEWORKS
                if leaf in framework.purposes
            ]
            children.append(
                {
                    "id": leaf,
                    "title": taxonomy.PURPOSE_TITLES[leaf],
                    "defaults": {target: taxonomy.default_framework(leaf, target) or "" for target in targets},
                    "frameworks": sorted(frameworks, key=lambda row: (_best_rank(row["states"]), str(row["id"]))),
                }
            )
        tree.append({"id": parent, "title": title, "children": children})
    return tree


def _framework_rows(targets: list[str]) -> list[dict[str, object]]:
    rows = [
        {
            "id": framework.id,
            "active": {target: framework.id in framework_catalog.active_service_ids(target) for target in targets},
            "purposes": list(framework.purposes),
            "tools": list(framework.tools),
            "states": {
                purpose: {
                    target: framework_catalog.framework_state(framework.id, purpose, target) for target in targets
                }
                for purpose in framework.purposes
            },
        }
        for framework in taxonomy.FRAMEWORKS
    ]
    return sorted(
        rows,
        key=lambda row: (
            min(_state_rank(state) for states in row["states"].values() for state in states.values()),
            str(row["id"]),
        ),
    )


def _harness_rows(targets: list[str]) -> list[dict[str, object]]:
    rows = [
        {
            "id": harness,
            "tool": tool,
            "active": {target: harness in framework_catalog.active_harness_ids(target) for target in targets},
        }
        for harness, tool in taxonomy.HARNESSES.items()
    ]
    return sorted(rows, key=lambda row: (all(not active for active in row["active"].values()), str(row["id"])))


def _group_rows(targets: list[str]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for group, title in taxonomy.GROUPS:
        parent_title = next((title for parent, title, leaves in taxonomy.PURPOSE_TREE if group in leaves), "")
        rows.append({"id": group, "title": title, "parent": parent_title, "tools": _tool_rows(group, targets)})
    return rows


def _skipped_rows(targets: list[str]) -> list[dict[str, object]]:
    rows: dict[str, dict[str, object]] = {}
    for tool in framework_catalog.TOOLS:
        states = {
            target: {
                "in_use": framework_catalog.tool_in_use(tool, target),
                "reason": framework_catalog.tool_deferred_reason(tool, target),
            }
            for target in targets
        }
        if all(state["in_use"] for state in states.values()):
            continue
        rows[tool.name] = {"name": tool.name, "targets": states}
    return [rows[name] for name in sorted(rows)]


def payload() -> dict[str, object]:
    """Everything the Taxonomy tab draws, for every target, built from the one taxonomy and the catalog."""
    targets = list(taxonomy.TARGETS)
    return {
        "targets": targets,
        "tree": _tree_rows(targets),
        "frameworks": _framework_rows(targets),
        "harnesses": _harness_rows(targets),
        "groups": _group_rows(targets),
        "skipped": _skipped_rows(targets),
        "known_inactive": {target: dict(taxonomy.KNOWN_INACTIVE_DEFAULTS.get(target, {})) for target in targets},
    }
