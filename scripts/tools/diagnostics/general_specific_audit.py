"""Report domain specifics sitting in general docs and general code, for the general-before-specific rule.

General documents and the shared code roots should name no domain. A hit is a prompt to move the
specific sentence or import down to its domain owner, or to record why it belongs here. The audit
only reports. It never fails a gate, because some general files legitimately name domains as
explicit exceptions.
"""

import argparse
import ast
import re
from pathlib import Path

from scripts.config import project_config as project_cfg

DOMAIN_TERMS = ("asr", "audiocpp", "sdcpp", "comfyui", "kobold", "llamacpp", "llama.cpp", "strata", "whisper")
TERM_PATTERN = re.compile(r"\b(" + "|".join(re.escape(term) for term in DOMAIN_TERMS) + r")\b", re.IGNORECASE)
DOMAIN_MODULES = (
    "scripts.launchers.asr",
    "scripts.launchers.audiocpp",
    "scripts.launchers.sdcpp",
    "scripts.launchers.koboldcpp",
    "scripts.launchers.llamacpp",
    "scripts.launchers.strata",
    "scripts.launchers.coding_agent",
    "scripts.config.asr",
    "scripts.config.audiocpp",
    "scripts.config.sdcpp",
    "scripts.config.strata",
    "scripts.config.comfyui",
    "scripts.config.coding_agent",
    "scripts.benchmarks.asr",
    "scripts.benchmarks.comfyui",
    "scripts.benchmarks.koboldcpp",
    "scripts.benchmarks.llamacpp",
    "scripts.benchmarks.coding_agent",
    "scripts.benchmarks.media_inputs",
)
GENERAL_CODE_ROOTS = (
    "scripts/shared",
    "scripts/benchmarks/shared",
    "scripts/launchers/shared",
    "scripts/review/checks",
    "scripts/review/lists",
)


def general_docs() -> list[Path]:
    """The general documents whose sentences should name no domain.

    Skills are excluded: each skill is domain-specific by design, so its name may say so.
    """
    docs = [project_cfg.BASE_DIR / "AGENTS.md", project_cfg.BASE_DIR / "notes/GROUPINGS-INDEX.md"]
    docs += [path for path in sorted((project_cfg.BASE_DIR / ".agents").rglob("*.md")) if "skills" not in path.parts]
    for relative in ("scripts/README.md", "scripts/benchmarks/README.md", "scripts/review/README.md"):
        docs.append(project_cfg.BASE_DIR / relative)
    return [path for path in docs if path.is_file()]


def doc_hits(path: Path, text: str) -> list[tuple[int, str, str]]:
    """Line, matched term, and line text for every domain term in one general document."""
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        match = TERM_PATTERN.search(line)
        if match:
            found.append((number, match.group(1).lower(), line.strip()))
    return found


def _imported_modules(node: ast.AST) -> list[str]:
    """The module names one import statement binds."""
    if isinstance(node, ast.ImportFrom) and node.module:
        return [node.module]
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    return []


def _is_domain(module: str) -> bool:
    return any(module == prefix or module.startswith(prefix + ".") for prefix in DOMAIN_MODULES)


def import_hits(tree: ast.Module) -> list[str]:
    """Domain modules imported by one general code file."""
    return sorted({module for node in ast.walk(tree) for module in _imported_modules(node) if _is_domain(module)})


def code_hits() -> list[tuple[str, int, str]]:
    """Every domain import inside the general code roots, as path, line, and module."""
    found = []
    for root_name in GENERAL_CODE_ROOTS:
        for path in sorted((project_cfg.BASE_DIR / root_name).rglob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (OSError, SyntaxError):
                continue
            for node in ast.walk(tree):
                for module in _imported_modules(node):
                    if _is_domain(module):
                        found.append(
                            (path.relative_to(project_cfg.BASE_DIR).as_posix(), getattr(node, "lineno", 0), module)
                        )
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    total = 0
    for path in general_docs():
        for number, term, line in doc_hits(path, path.read_text(encoding="utf-8", errors="ignore")):
            print(f"DOC {path.relative_to(project_cfg.BASE_DIR).as_posix()}:{number} [{term}] {line[:120]}")
            total += 1
    for relative, number, module in code_hits():
        print(f"CODE {relative}:{number} imports {module}")
        total += 1
    print(f"{total} general-specific hit(s); move each to its domain owner or record why it belongs here")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
