"""Every name the launcher config re-exports must still be referenced somewhere.

The config module is a facade over the launcher settings modules: callers read `cfg.NAME`.
A name nothing reads is dead surface that hides which module owns the value, so it fails here.
The scan reads every module under `scripts/`, resolves any binding of the config module,
and counts the names read through it.
"""

import argparse
import ast

from scripts.config import project_config as project_cfg
from scripts.review.reuse import MAX_REPORTED
from scripts.review.section_output import emit_findings

CONFIG_MODULE = "scripts.launchers.launcher_config"
CONFIG_PATH = project_cfg.LAUNCHER_CONFIG_PATH


def exports(tree: ast.Module) -> set[str]:
    """Names listed in the module's `__all__`."""
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "__all__":
            value = node.value
            if not isinstance(value, (ast.List, ast.Tuple)):
                return set()
            return {
                element.value
                for element in value.elts
                if isinstance(element, ast.Constant) and isinstance(element.value, str)
            }
    return set()


def bound_names(tree: ast.Module) -> set[str]:
    """Local names that refer to the config module, whatever the import form calls them."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "scripts.launchers":
            names.update((alias.asname or alias.name) for alias in node.names if alias.name == "launcher_config")
        elif isinstance(node, ast.ImportFrom) and node.module == CONFIG_MODULE:
            names.add("launcher_config")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == CONFIG_MODULE:
                    names.add(alias.asname or "launcher_config")
    return names


def references(tree: ast.Module) -> set[str]:
    """Names this module reads from the config facade, as attributes or direct imports."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == CONFIG_MODULE:
            found.update(alias.name for alias in node.names)
    bound = bound_names(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in bound:
            found.add(node.attr)
    return found


def unused_exports() -> list[str]:
    """Exported names no module under `scripts/` references."""
    exported = exports(ast.parse(CONFIG_PATH.read_text(encoding="utf-8")))
    used: set[str] = set()
    for path in project_cfg.SCRIPTS_DIR.rglob("*.py"):
        if path == CONFIG_PATH:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        used.update(references(tree))
    return sorted(exported - used)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    dead = unused_exports()
    if dead:
        emit_findings([f"{CONFIG_MODULE}.__all__: {name}" for name in dead[:MAX_REPORTED]])
        print(f"[FAIL] Config facade: {len(dead)} unused re-export(s)")
        return 1
    print("[OK] Config facade: every re-export is referenced")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
