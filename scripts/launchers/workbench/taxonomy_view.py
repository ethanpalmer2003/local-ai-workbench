"""Taxonomy tab payload: one backend-built tree of purposes, engines, tools, harnesses and skipped rows."""

from scripts.config.shared import framework_taxonomy as taxonomy
from scripts.download.frameworks import framework_catalog

STATE_ORDER = {"default": 0, "active": 1, "inactive": 2}


def _state_rank(state: str) -> int:
    return STATE_ORDER.get(state, len(STATE_ORDER))


def _target_title(target: str) -> str:
    return taxonomy.TARGET_TITLES[target]


def _same(values: list[str]) -> bool:
    return bool(values) and all(value == values[0] for value in values)


def _badge(text: str, state: str, title: str = "") -> dict[str, str]:
    return {"text": text, "state": state, "title": title or text}


def _default_badges(targets: list[str], defaults: dict[str, str]) -> list[dict[str, str]]:
    values = [defaults[target] or "" for target in targets]
    if _same(values):
        if values[0]:
            title = f"default on {' and '.join(_target_title(target) for target in targets)}"
            return [_badge(values[0], "default", title)]
        title = f"no default on {' or '.join(_target_title(target) for target in targets)}"
        return [_badge("none", "muted", title)]
    return [
        _badge(f"{_target_title(target)}: {value or 'none'}", "default" if value else "muted")
        for target, value in zip(targets, values, strict=True)
    ]


def _state_badges(
    targets: list[str], states: dict[str, str], reasons: dict[str, str] | None = None
) -> list[dict[str, str]]:
    reasons = reasons or {}
    values = [states[target] for target in targets]
    target_reasons = [reasons.get(target, "") for target in targets]
    if _same(values) and _same(target_reasons):
        reason = target_reasons[0]
        title = f"{values[0]} ({reason})" if reason else values[0]
        return [_badge(values[0], values[0], title)]
    badges = []
    for target, state, reason in zip(targets, values, target_reasons, strict=True):
        title = f"{_target_title(target)}: {state}" + (f" ({reason})" if reason else "")
        badges.append(_badge(f"{_target_title(target)} {state}", state, title))
    return badges


def _flag_states(targets: list[str], flags: dict[str, bool]) -> dict[str, str]:
    return {target: "active" if flags[target] else "inactive" for target in targets}


def _reason_text(targets: list[str], reasons: dict[str, str]) -> str:
    values = [reasons.get(target, "") for target in targets]
    if _same(values):
        return values[0]
    return "; ".join(f"{_target_title(target)}: {reasons[target]}" for target in targets if reasons.get(target))


def _node(
    node_id: str,
    title: str,
    kind: str,
    *,
    badges: list[dict[str, str]] | None = None,
    meta: list[str] | None = None,
    children: list[dict[str, object]] | None = None,
    open_default: bool = False,
    search_extra: str = "",
) -> dict[str, object]:
    children = children or []
    meta = [item for item in (meta or []) if item]
    badges = badges or []
    parts = [
        node_id,
        title,
        search_extra,
        *[badge["text"] for badge in badges],
        *meta,
        *[str(child["search"]) for child in children],
    ]
    return {
        "id": node_id,
        "title": title,
        "kind": kind,
        "badges": badges,
        "meta": meta,
        "children": children,
        "open": open_default,
        "search": " ".join(part for part in parts if part).lower(),
    }


def _purpose_section(targets: list[str]) -> dict[str, object]:
    parent_nodes = []
    for parent, parent_title, leaves in taxonomy.PURPOSE_TREE:
        leaf_nodes = []
        for leaf in leaves:
            defaults = {target: taxonomy.default_framework(leaf, target) or "" for target in targets}
            entries = []
            for framework in taxonomy.FRAMEWORKS:
                if leaf not in framework.purposes:
                    continue
                states = {target: framework_catalog.framework_state(framework.id, leaf, target) for target in targets}
                if all(state == "default" for state in states.values()):
                    continue
                entries.append(
                    (
                        min(_state_rank(state) for state in states.values()),
                        framework.id,
                        _node(
                            f"{leaf}:{framework.id}",
                            framework.id,
                            "entry",
                            badges=_state_badges(targets, states),
                            search_extra=" ".join(f"{target} {state}" for target, state in states.items()),
                        ),
                    )
                )
            ordered = [node for _rank, _entry_id, node in sorted(entries)]
            leaf_nodes.append(
                _node(
                    leaf,
                    taxonomy.PURPOSE_TITLES[leaf],
                    "leaf",
                    badges=_default_badges(targets, defaults),
                    children=ordered,
                    search_extra=" ".join(defaults.values()),
                )
            )
        parent_nodes.append(_node(parent, parent_title, "parent", children=leaf_nodes, open_default=True))
    return _node("purposes", "Purpose tree", "section", children=parent_nodes, open_default=True)


def _tools_by_owner() -> dict[str, list[framework_catalog.ToolSpec]]:
    owners: dict[str, list[framework_catalog.ToolSpec]] = {}
    for tool in framework_catalog.TOOLS:
        _section, _leaf, owner = taxonomy.component_owner(tool.name)
        owners.setdefault(owner, []).append(tool)
    return owners


def _tool_node(tool: framework_catalog.ToolSpec, targets: list[str]) -> dict[str, object]:
    name = str(tool.name)
    flags = {target: framework_catalog.tool_in_use(tool, target) for target in targets}
    reasons = {target: framework_catalog.tool_deferred_reason(tool, target) for target in targets}
    return _node(
        name,
        name,
        "tool",
        badges=_state_badges(targets, _flag_states(targets, flags), reasons),
        meta=[_reason_text(targets, reasons)],
        search_extra=" ".join(f"{target} {flags[target]} {reasons[target]}" for target in targets),
    )


def _engine_node(
    entry: taxonomy.Engine, leaf: str, targets: list[str], tools: list[framework_catalog.ToolSpec]
) -> dict[str, object]:
    framework_ids = {framework.id for framework in taxonomy.FRAMEWORKS}
    if entry.id in framework_ids:
        flags = {target: entry.id in framework_catalog.active_service_ids(target) for target in targets}
    else:
        flags = {target: any(framework_catalog.tool_in_use(tool, target) for tool in tools) for target in targets}
    if len(tools) == 1 and (tools[0].name == entry.id or tools[0].name.casefold() == entry.title.casefold()):
        reasons = {target: framework_catalog.tool_deferred_reason(tools[0], target) for target in targets}
        return _node(
            entry.id,
            entry.title,
            "engine",
            badges=_state_badges(targets, _flag_states(targets, flags), reasons),
            meta=[_reason_text(targets, reasons)],
            search_extra=f"{entry.id} {leaf} {' '.join(entry.tools)} {tools[0].name} {' '.join(f'{target} {flags[target]}' for target in targets)}",
        )
    children = [_tool_node(tool, targets) for tool in sorted(tools, key=lambda item: str(item.name))]
    return _node(
        entry.id,
        entry.title,
        "engine",
        badges=_state_badges(targets, _flag_states(targets, flags)),
        children=children,
        search_extra=f"{entry.id} {leaf} {' '.join(entry.tools)} {' '.join(f'{target} {flags[target]}' for target in targets)}",
    )


def _engine_section(targets: list[str], owners: dict[str, list[framework_catalog.ToolSpec]]) -> dict[str, object]:
    leaf_nodes = []
    for leaf, leaf_title, entries in taxonomy.ENGINE_GROUPS:
        children = [_engine_node(entry, leaf, targets, owners.get(entry.id, [])) for entry in entries]
        leaf_nodes.append(_node(leaf, leaf_title, "leaf", children=children, open_default=True))
    return _node("frameworks", "Frameworks", "section", children=leaf_nodes, open_default=True)


def _tool_section(targets: list[str], owners: dict[str, list[framework_catalog.ToolSpec]]) -> dict[str, object]:
    leaf_nodes = []
    for leaf, leaf_title, entries in taxonomy.TOOL_LEAVES:
        children = []
        for entry in entries:
            tools = sorted(owners.get(entry.id, []), key=lambda item: str(item.name))
            children.extend(_tool_node(tool, targets) for tool in tools)
        leaf_nodes.append(_node(leaf, leaf_title, "leaf", children=children, open_default=True))
    return _node("tools", "Tools", "section", children=leaf_nodes, open_default=True)


def _harness_section(targets: list[str]) -> dict[str, object]:
    nodes = []
    for harness, tool_prefix in taxonomy.HARNESSES.items():
        flags = {target: harness in framework_catalog.active_harness_ids(target) for target in targets}
        nodes.append(
            _node(
                harness,
                harness,
                "harness",
                badges=_state_badges(targets, _flag_states(targets, flags)),
                meta=[tool_prefix],
                search_extra=f"{tool_prefix} {' '.join(f'{target} {flags[target]}' for target in targets)}",
            )
        )
    return _node("harnesses", "Harnesses", "section", children=nodes, open_default=True)


def _skipped_section(targets: list[str]) -> dict[str, object]:
    rows: dict[str, dict[str, object]] = {}
    for tool in framework_catalog.TOOLS:
        name = str(tool.name)
        flags = rows.setdefault(
            name, {"tool": tool, "in_use": dict.fromkeys(targets, False), "reason": dict.fromkeys(targets, "")}
        )
        for target in targets:
            flags["in_use"][target] = bool(flags["in_use"][target]) or framework_catalog.tool_in_use(tool, target)
            reason = framework_catalog.tool_deferred_reason(tool, target)
            if reason and not flags["reason"][target]:
                flags["reason"][target] = reason
    nodes = []
    for name in sorted(rows):
        row = rows[name]
        if all(row["in_use"].values()):
            continue
        nodes.append(
            _node(
                name,
                name,
                "tool",
                badges=_state_badges(targets, _flag_states(targets, row["in_use"]), row["reason"]),
                meta=[_reason_text(targets, row["reason"])],
                search_extra=" ".join(
                    f"{target} {row['in_use'][target]} {row['reason'][target]}" for target in targets
                ),
            )
        )
    return _node("skipped", "Skipped tools", "section", children=nodes, open_default=True)


def payload() -> dict[str, object]:
    """Everything the Taxonomy tab draws: backend-built sections of nodes for every target."""
    targets = list(taxonomy.TARGETS)
    owners = _tools_by_owner()
    return {
        "targets": targets,
        "header": f"Targets: {', '.join(_target_title(target) for target in targets)}",
        "sections": [
            _purpose_section(targets),
            _engine_section(targets, owners),
            _tool_section(targets, owners),
            _harness_section(targets),
            _skipped_section(targets),
        ],
        "known_inactive": {target: dict(taxonomy.KNOWN_INACTIVE_DEFAULTS.get(target, {})) for target in targets},
    }
