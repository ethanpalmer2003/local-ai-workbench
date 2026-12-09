"""Plan retiring llama.cpp profiles whose model is being removed.

`model_admin remove --retire-profiles` moves the matching LLAMACPP_PROFILES entries
and the assignments building them out of the live profiles file, appends plain
entries to the retired record, and moves INIs no remaining profile uses. Planning
is pure text work over the profiles file, so a dry run prints the whole move before
anything is written.
"""

import ast
import pprint
import re
import shutil
from dataclasses import dataclass
from datetime import date

from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.launchers import launcher_config as launcher_cfg
from scripts.launchers.llamacpp.llamacpp_profiles import LLMProfile

LLAMACPP = project_cfg.component("llamacpp")
PROFILES_PATH = LLAMACPP.launcher_dir / "llamacpp_profiles.py"
RETIRED_PROFILES_PATH = LLAMACPP.launcher_dir / "retired" / "profiles.py"
INI_DIR = launcher_cfg.LLAMACPP_INI_DIR
RETIRED_INI_DIR = INI_DIR / "retired"


@dataclass(frozen=True)
class ProfileRetirement:
    """One --retire-profiles plan: what leaves the live map and what the retired record gains."""

    names: tuple[str, ...]
    removed: tuple[str, ...]
    entries: dict[str, dict[str, object]]
    inis: tuple[str, ...]
    leftovers: tuple[str, ...]
    updated_text: str


def _assignments(tree: ast.Module) -> dict[str, ast.stmt]:
    """Top-level assignment statements by target name, for the profile variables."""
    found: dict[str, ast.stmt] = {}
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            found[node.target.id] = node
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found[target.id] = node
    return found


def _assigned_value(node: ast.stmt) -> ast.expr | None:
    """The value an assignment statement stores, or None for a bare annotation."""
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        return node.value
    return None


def _referenced_names(node: ast.AST) -> set[str]:
    """Every variable name a statement reads."""
    return {child.id for child in ast.walk(node) if isinstance(child, ast.Name)}


def _profiles_dict(tree: ast.Module) -> tuple[ast.Dict | None, ast.stmt | None]:
    """The LLAMACPP_PROFILES literal and the assignment statement that holds it."""
    for name, node in _assignments(tree).items():
        value = _assigned_value(node)
        if name == "LLAMACPP_PROFILES" and isinstance(value, ast.Dict):
            return value, node
    return None, None


def _retiring_variables(assigns: dict[str, ast.stmt], seeds: set[str]) -> set[str]:
    """The seed variables plus every assignment variable their values read, transitively."""
    retiring = set(seeds)
    changed = True
    while changed:
        changed = False
        for name in list(retiring):
            node = assigns.get(name)
            value = _assigned_value(node) if node is not None else None
            if value is None:
                continue
            for ref in (_referenced_names(value) & assigns.keys()) - retiring:
                retiring.add(ref)
                changed = True
    return retiring


def _dict_literal(value: ast.Dict, kept: list[tuple[ast.expr, ast.expr]], text: str) -> list[str]:
    """The rebuilt LLAMACPP_PROFILES literal from the entries that stay."""
    first_line = text.splitlines()[value.lineno - 1]
    prefix = first_line[: value.col_offset]
    parts = [f"{ast.get_source_segment(text, key)}: {ast.get_source_segment(text, item)}" for key, item in kept]
    one_line = prefix + "{" + ", ".join(parts) + "}\n"
    if len(one_line) <= 120:
        return [one_line]
    return [prefix + "{\n", *[f"    {part},\n" for part in parts], "}\n"]


def _apply_edits(lines: list[str], edits: list[tuple[int, int, list[str]]]) -> str:
    """Apply line-span replacements bottom-up, then collapse the blank runs removals leave."""
    for start, end, replacement in sorted(edits, key=lambda edit: edit[0], reverse=True):
        lines[start:end] = replacement
    return re.sub(r"\n{3,}", "\n\n", "".join(lines))


def _retirement_leftovers(tree: ast.Module, retiring: set[str], dict_assign: ast.stmt | None) -> tuple[str, ...]:
    """Helpers and assignments still reading a retired variable after the move."""
    found: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            for ref in sorted(_referenced_names(node) & retiring):
                found.add(f"helper function {node.name} still references {ref}")
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node is not dict_assign:
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)] if isinstance(node, ast.Assign) else []
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                targets = [node.target.id]
            for target in targets:
                if target not in retiring:
                    for ref in sorted(_referenced_names(node) & retiring):
                        found.add(f"assignment {target} still references {ref}")
    return tuple(sorted(found))


def retirement_plan(model: model_cfg.ModelDownload, text: str, profiles: dict[str, LLMProfile]) -> ProfileRetirement:
    """Plan retiring every live profile built on `model` without touching the file yet.

    Matching entries leave the LLAMACPP_PROFILES literal, the variables that build them
    leave with their leading comments, and the retired record gains one plain entry per
    profile. Helpers and docs that still mention the model are reported, never edited.
    """
    matching = {name: profile for name, profile in profiles.items() if profile.model == model.label}
    if not matching:
        return ProfileRetirement((), (), {}, (), (), text)
    tree = ast.parse(text)
    assigns = _assignments(tree)
    dict_node, dict_assign = _profiles_dict(tree)
    pairs = list(zip(dict_node.keys, dict_node.values, strict=True)) if dict_node is not None else []
    seeds = {
        item.id
        for key, item in pairs
        if isinstance(key, ast.Constant) and key.value in matching and isinstance(item, ast.Name)
    }
    retiring = _retiring_variables(assigns, seeds)
    lines = text.splitlines(keepends=True)
    edits: list[tuple[int, int, list[str]]] = []
    for name in retiring:
        node = assigns.get(name)
        if node is None or node.end_lineno is None:
            continue
        start = node.lineno - 1
        while start > 0 and lines[start - 1].lstrip().startswith("#"):
            start -= 1
        edits.append((start, node.end_lineno, []))
    if dict_assign is not None and dict_node is not None and dict_assign.end_lineno is not None:
        kept: list[tuple[ast.expr, ast.expr]] = []
        for key, item in pairs:
            retiring_key = isinstance(key, ast.Constant) and key.value in matching
            if key is not None and not retiring_key:
                kept.append((key, item))
        edits.append((dict_assign.lineno - 1, dict_assign.end_lineno, _dict_literal(dict_node, kept, text)))
    entries: dict[str, dict[str, object]] = {}
    for name, profile in matching.items():
        entry: dict[str, object] = {"model": profile.model, "ini": profile.ini, "extra": dict(profile.extra_args)}
        if profile.flags:
            entry["flags"] = list(profile.flags)
        entries[name] = entry
    remaining_inis = {profile.ini for name, profile in profiles.items() if name not in matching}
    inis = tuple(sorted({profile.ini for profile in matching.values()} - remaining_inis))
    return ProfileRetirement(
        names=tuple(matching),
        removed=tuple(sorted(retiring)),
        entries=entries,
        inis=inis,
        leftovers=_retirement_leftovers(tree, retiring, dict_assign),
        updated_text=_apply_edits(lines, edits),
    )


def retired_append(model: model_cfg.ModelDownload, retirement: ProfileRetirement) -> str:
    """The text retirement appends to retired/profiles.py, in that file's plain style."""
    block = [
        f"\n# - {model.label} retired {date.today().isoformat()} by model_admin remove --retire-profiles.\n",
        "PROFILES.update(\n    {\n",
    ]
    for name, entry in retirement.entries.items():
        rendered = pprint.pformat(entry, width=100, sort_dicts=True)
        block.append(f"        {name!r}: {rendered.replace(chr(10), chr(10) + '        ')},\n")
    block.append("    }\n)\n")
    return "".join(block)


def move_retired_inis(retirement: ProfileRetirement) -> None:
    for ini in retirement.inis:
        source = INI_DIR / ini
        if source.is_file():
            RETIRED_INI_DIR.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(RETIRED_INI_DIR / ini))
            print(f"[OK] {source} -> {RETIRED_INI_DIR / ini}")
