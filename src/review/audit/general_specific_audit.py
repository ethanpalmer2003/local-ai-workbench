"""Enforce domain specifics stay in their domain owners, not general docs or shared code.

The check reads general documents and general code roots for domain terms and domain imports. A
hit must be classified in KNOWN_DOC_EXEMPTIONS or KNOWN_CODE_EXEMPTIONS, and a stale exemption
fails too.
"""

import argparse
import ast
import re
from pathlib import Path

from src.config import project_config as project_cfg
from src.shared.tables import render_table

DOMAIN_TERMS = ("asr", "audiocpp", "sdcpp", "comfyui", "kobold", "llamacpp", "llama.cpp", "strata", "whisper")
TERM_PATTERN = re.compile(r"\b(" + "|".join(re.escape(term) for term in DOMAIN_TERMS) + r")\b", re.IGNORECASE)
LINK_TARGET = re.compile(r"\]\([^)]*\)")
DOMAIN_HINTS = tuple(term.replace(".", "") for term in DOMAIN_TERMS) + ("coding_agent", "media_inputs")


def _in_domain_tree(parts: tuple[str, ...]) -> bool:
    return any(part == hint or part.startswith(hint) for part in parts for hint in DOMAIN_HINTS)


def _domain_modules() -> tuple[str, ...]:
    """Domain module roots, discovered from the domain folders under each launcher/config/benchmark tree."""
    modules: set[str] = set()
    for area in ("config", "launchers", "benchmarks"):
        root = project_cfg.SRC_DIR / area
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            relative = path.relative_to(root)
            if path.is_dir() and path.name not in {"__pycache__", "shared"} and _in_domain_tree(relative.parts):
                modules.add(f"src.{area}.{'.'.join(relative.parts)}")
    return tuple(sorted(name for name in modules if name.rpartition(".")[0] not in modules))


def _general_code_roots() -> tuple[str, ...]:
    """Non-domain shared trees and the review rule trees."""
    roots = [project_cfg.SHARED_DIR]
    for path in sorted(project_cfg.SRC_DIR.rglob("shared")):
        if not path.is_dir() or path == project_cfg.SHARED_DIR or "__pycache__" in path.parts:
            continue
        relative = path.relative_to(project_cfg.SRC_DIR)
        if "tests" in relative.parts or "frameworks" in relative.parts or _in_domain_tree(relative.parts):
            continue
        roots.append(path)
    roots.extend(project_cfg.REVIEW_DIR / name for name in ("checks", "registries"))
    return tuple(sorted(project_cfg.repo_relative(path) for path in roots))


DOMAIN_MODULES = _domain_modules()
GENERAL_CODE_ROOTS = _general_code_roots()

KNOWN_DOC_EXEMPTIONS: dict[tuple[str, str], str] = {
    (".agents/rules/FOLDERS.md", "asr"): "the speech principle names the two members it groups",
    ("docs/GENERATED-GROUPINGS.md", "asr"): "the Specifics table names the ASR coverage scope it indexes",
    (".agents/rules/FOLDERS.md", "llama.cpp"): "the exceptions sentence names the shared installs it excepts",
    (".agents/SKILLS.md", "strata"): "the skill index names the skills it lists",
    ("src/README.md", "llama.cpp"): "the task index names the domain guides it points to",
    ("src/README.md", "strata"): "the task index names the domain guides it points to",
    ("src/README.md", "asr"): "the task index names the domain guides it points to",
    ("src/README.md", "comfyui"): "the task index names the domain guides it points to",
    ("src/benchmarks/README.md", "asr"): "the area index names the runners it lists",
}

KNOWN_CODE_EXEMPTIONS: dict[tuple[str, str], str] = {
    (
        "src/benchmarks/shared/backends.py",
        "src.launchers.speech.both.audiocpp",
    ): "this module owns starting the native benchmark backends; the registry is its domain edge",
    (
        "src/benchmarks/shared/backends.py",
        "src.launchers.koboldcpp",
    ): "this module owns starting the native benchmark backends; the registry is its domain edge",
    (
        "src/benchmarks/shared/backends.py",
        "src.launchers.sdcpp",
    ): "this module owns starting the native benchmark backends; the registry is its domain edge",
    (
        "src/review/checks/workbench/frontend_wiring.py",
        "src.launchers.speech.both.audiocpp",
    ): "the check reads the audiocpp streaming defaults it verifies the front end against",
    (
        "src/review/checks/workbench/frontend_wiring.py",
        "src.launchers.speech.asr.shared",
    ): "the check reads the stage combinations it verifies the workbench UI against",
    (
        "src/review/checks/workbench/frontend_checks.py",
        "src.launchers.speech.asr.shared",
    ): "the check reads the service owner mapping it verifies the workbench UI against",
    (
        "src/review/checks/model_references.py",
        "src.config.speech.both.audiocpp",
    ): "the check resolves the audiocpp server's selected models against the catalog",
    (
        "src/benchmarks/shared/strata.py",
        "src.config.coding_agent",
    ): "the shared Strata benchmark runtime reads the coding client service port",
    (
        "src/benchmarks/shared/strata.py",
        "src.config.strata",
    ): "the shared Strata benchmark runtime copies the Strata connection type",
    (
        "src/review/checks/overlay_access.py",
        "src.config.comfyui.workflow_overrides",
    ): "the check imports the placeholder constant whose workflow use it scans for",
    (
        "src/review/registries/taxonomies.py",
        "src.benchmarks.speech.asr.coverage",
    ): "the registry reads the coverage ledger's values from their owner, ASR coverage",
    (
        "src/review/registries/taxonomies.py",
        "src.config.speech.asr.file_profiles",
    ): "the registry reads the ASR file profiles from their owner",
}


def _general_docs() -> list[Path]:
    """The general documents whose sentences should name no domain.

    Skills are excluded: each skill is domain-specific by design, so its name may say so.
    """
    docs = [project_cfg.BASE_DIR / "docs/GENERATED-GROUPINGS.md"]
    docs += [path for path in sorted((project_cfg.BASE_DIR / ".agents").rglob("*.md")) if "skills" not in path.parts]
    for relative in ("src/README.md", "src/benchmarks/README.md", "src/review/README.md"):
        docs.append(project_cfg.BASE_DIR / relative)
    return [path for path in docs if path.is_file()]


def _doc_hits(path: Path, text: str) -> list[tuple[int, str, str]]:
    """Line, matched term, and line text for every domain term in one general document.

    Link targets are stripped first, so a pointer at a domain owner is not a prose mention.
    """
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        match = TERM_PATTERN.search(LINK_TARGET.sub("]()", line))
        if match:
            found.append((number, match.group(1).lower(), line.strip()))
    return found


def _known_doc(relative: str, term: str) -> str | None:
    """Why a document hit is exempt, or None when it still needs classifying."""
    return KNOWN_DOC_EXEMPTIONS.get((relative, term))


def _known_code(relative: str, module: str) -> str | None:
    """Why a code hit is exempt, or None when it still needs classifying."""
    return KNOWN_CODE_EXEMPTIONS.get((relative, module))


def _imported_modules(node: ast.AST) -> list[str]:
    """The module names one import statement binds."""
    if isinstance(node, ast.ImportFrom) and node.module:
        return [node.module]
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    return []


def _is_domain(module: str) -> bool:
    return any(module == prefix or module.startswith(prefix + ".") for prefix in DOMAIN_MODULES)


def _import_hits(tree: ast.Module) -> list[str]:
    """Domain modules imported by one general code file."""
    return sorted({module for node in ast.walk(tree) for module in _imported_modules(node) if _is_domain(module)})


def _code_hits() -> list[tuple[str, int, str]]:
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
    unknown = 0
    known = 0
    used_doc: set[tuple[str, str]] = set()
    used_code: set[tuple[str, str]] = set()
    for path in _general_docs():
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        for number, term, line in _doc_hits(path, path.read_text(encoding="utf-8", errors="ignore")):
            reason = _known_doc(relative, term)
            if reason is None:
                print(f"[INFO] DOC {relative}:{number} [{term}] {line[:120]}")
                unknown += 1
            else:
                print(f"[INFO] DOC {relative}:{number} [{term}] known: {reason}")
                used_doc.add((relative, term))
                known += 1
    for relative, number, module in _code_hits():
        reason = _known_code(relative, module)
        if reason is None:
            print(f"[INFO] CODE {relative}:{number} imports {module}")
            unknown += 1
        else:
            print(f"[INFO] CODE {relative}:{number} imports {module} known: {reason}")
            used_code.add((relative, module))
            known += 1
    stale = sorted(set(KNOWN_DOC_EXEMPTIONS) - used_doc) + sorted(set(KNOWN_CODE_EXEMPTIONS) - used_code)
    if stale:
        print(
            render_table(
                [[relative, name, "no longer fires, remove it"] for relative, name in stale],
                ("file", "exemption", "finding"),
            )
        )
    if unknown or stale:
        print(
            f"[FAIL] General-specific audit: {unknown} unclassified, {len(stale)} stale; "
            "move each to its domain owner or record why"
        )
        return 1
    print(f"[OK] General-specific audit: 0 unclassified, {known} known")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
