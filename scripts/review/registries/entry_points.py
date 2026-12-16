"""Every runnable entry point under tools/ and review/: what it is for, kept current by test.

Kinds are report (reads and prints, changes nothing), check (judges, non-zero on findings),
generate (writes derived files), and act (changes state, installs, or runs things). A new main()
fails test_entry_points until it is classified here, so the census never silently goes stale.
Descriptions come from each module's own docstring, so there is nothing else to update.

dotted module to kind. The scanner in test_entry_points derives the same keys from source

the review root already covers its registries and checks subtrees. Listing them again would
  spell segments that a folder rename then has to hunt down in every consumer
"""

import argparse
import ast
from dataclasses import dataclass
from pathlib import Path

from scripts.review.core.config import REVIEW
from scripts.shared.tables import render_table

ALL: dict[str, str] = {
    "scripts.review": "check",
    "scripts.review.audit.package_audit": "check",
    "scripts.review.checks.style.annotations": "check",
    "scripts.review.checks.style.bare_any": "check",
    "scripts.review.checks.style.comments": "check",
    "scripts.review.checks.dead_code": "check",
    "scripts.review.checks.docs": "check",
    "scripts.review.checks.dynamic_imports": "check",
    "scripts.review.checks.style.expression": "check",
    "scripts.review.checks.frontend_wiring": "check",
    "scripts.review.checks.json_boundaries": "check",
    "scripts.review.audit.import_floors": "check",
    "scripts.review.registries.hardcoded_paths": "check",
    "scripts.review.audit.inventory_code": "check",
    "scripts.review.checks.layout": "check",
    "scripts.review.checks.style.line_length": "check",
    "scripts.review.checks.model_references": "check",
    "scripts.review.checks.network_timeouts": "check",
    "scripts.review.checks.style.nested_calls": "check",
    "scripts.review.checks.overlay_access": "check",
    "scripts.review.checks.owned_tokens": "check",
    "scripts.review.checks.platform_boundaries": "check",
    "scripts.review.audit.package_markers": "check",
    "scripts.review.checks.style.semicolons": "check",
    "scripts.review.checks.similarity": "check",
    "scripts.review.checks.spellings": "check",
    "scripts.review.checks.technical_writing": "check",
    "scripts.review.checks.type_casts": "check",
    "scripts.review.checks.typescript": "check",
    "scripts.review.registries.taxonomies": "check",
    "scripts.review.checks.typography": "check",
    "scripts.review.checks.unslop": "check",
    "scripts.review.checks.style.walrus": "check",
    "scripts.review.audit.yaml_style": "check",
    "scripts.review.tools.atomic_writes": "report",
    "scripts.review.tools.engineering_balance": "report",
    "scripts.review.tools.format_py": "act",
    "scripts.review.tools.format_staged": "act",
    "scripts.review.registries.gate_times": "report",
    "scripts.review.tools.handoff": "generate",
    "scripts.review.registries.limits": "report",
    "scripts.review.registries.codecharta": "report",
    "scripts.review.registries.entry_points": "report",
    "scripts.review.registries.index_status": "report",
    "scripts.review.registries.jscpd_report": "report",
    "scripts.review.registries.manual_gates": "report",
    "scripts.review.registries.navigation": "generate",
    "scripts.review.registries.work_queues": "report",
    "scripts.review.output_lines": "check",
    "scripts.review.tools.commit_privacy": "check",
    "scripts.review.registries.restrictions": "report",
    "scripts.review.tools.payload_boundaries": "report",
    "scripts.review.tools.platform_audit": "report",
    "scripts.review.tools.ruff_ignores": "report",
    "scripts.review.tools.test_coupling": "report",
    "scripts.review.tools.tree_sizes": "report",
    "scripts.review.tools.wrapper_audit": "report",
    "scripts.review.voice_references": "report",
    "scripts.tools.reporting.asr_engines": "generate",
    "scripts.tools.reporting.capability_matrix": "generate",
    "scripts.tools.reporting.default_stack": "generate",
    "scripts.tools.maintenance.cleanup": "act",
    "scripts.tools.maintenance.local_state": "check",
    "scripts.tools.reporting.engine_roster": "generate",
    "scripts.tools.reporting.harness_coverage": "generate",
    "scripts.tools.reporting.language_matrix": "generate",
    "scripts.review.audit.local_work": "report",
    "scripts.review.audit.locate_files": "report",
    "scripts.review.audit.option_sprawl": "check",
    "scripts.review.audit.trash_inventory": "report",
    "scripts.tools.land": "act",
    "scripts.tools.reporting.model_support": "report",
    "scripts.review.audit.windows.low_integrity": "report",
    "scripts.review.audit.general_specific_audit": "report",
    "scripts.review.audit.duplicate_tests": "report",
    "scripts.review.audit.generated_files": "report",
    "scripts.review.audit.kind_audit": "report",
    "scripts.review.audit.minimality_audit": "report",
    "scripts.review.audit.uncited_numbers": "report",
    "scripts.review.audit.visibility_audit": "check",
    "scripts.tools.maintenance.framework_admin": "act",
    "scripts.tools.maintenance.model_admin": "act",
    "scripts.tools.maintenance.strata_pack_admin": "act",
    "scripts.tools.probe_runner": "act",
    "scripts.tools.maintenance.python_upgrade": "check",
    "scripts.tools.refresh_index": "act",
    "scripts.tools.maintenance.rename_path": "act",
    "scripts.tools.maintenance.rewrite_imports": "act",
    "scripts.review.audit.rocm_inventory": "report",
    "scripts.tools.reporting.sample_code": "generate",
    "scripts.tools.stage_runner": "act",
    "scripts.tools.maintenance.state_cleanup": "act",
    "scripts.review.audit.windows.strata_profile": "report",
    "scripts.tools.reporting.yaml_table": "report",
    "scripts.tools.input.get_tts_voices": "act",
    "scripts.tools.input.split_from_csv": "act",
    "scripts.tools.input.tune_silence": "report",
}

ROOTS = (REVIEW.tools_root, REVIEW.review_root)

KINDS = ("report", "check", "generate", "act")


@dataclass(frozen=True)
class EntryPoint:
    module: str
    kind: str
    summary: str


def _dotted(path: Path) -> str:
    """The -m name for a file under scripts/: review/__main__.py runs as scripts.review."""
    relative = path.relative_to(REVIEW.root).with_suffix("")
    parts = list(relative.parts)
    if parts[-1] == "__main__":
        parts.pop()
    return ".".join(parts)


def _discovered() -> list[str]:
    """Every module with a main() under the command roots, derived from source."""
    found = set()
    for root in ROOTS:
        for path in root.rglob("*.py"):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (OSError, SyntaxError):
                continue
            if any(isinstance(node, ast.FunctionDef) and node.name == "main" for node in ast.walk(tree)):
                found.add(_dotted(path))
    return sorted(found)


def _source(module: str) -> Path | None:
    """The file behind a dotted name. Scripts.review runs as its __main__ module."""
    if module == "scripts.review":
        module = "scripts.review.__main__"
    path = REVIEW.root / Path(*module.split(".")).with_suffix(".py")
    return path if path.is_file() else None


def _summary(module: str) -> str:
    """The module docstring's first line. Empty when the module has none."""
    path = _source(module)
    if path is None:
        return ""
    try:
        text = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8"))) or ""
    except (OSError, SyntaxError):
        return ""
    return text.splitlines()[0] if text else ""


def entries(kind: str | None = None) -> list[EntryPoint]:
    """The registered entry points, optionally filtered to one kind."""
    return [
        EntryPoint(module, entry_kind, _summary(module))
        for module, entry_kind in sorted(ALL.items())
        if kind is None or entry_kind == kind
    ]


def _report(kind: str | None = None) -> str:
    """The census as an aligned table, for the console or an answer."""
    return render_table(
        [[entry.module, entry.kind, entry.summary] for entry in entries(kind)], ["module", "kind", "summary"]
    )


def _reporters_page() -> str:
    """The checked-in index of documentation functions, regenerated, never hand-edited."""
    lines = [
        "# Generated reporters index",
        "",
        "Generated by `python -m scripts.review.registries.entry_points --kind report --markdown`; do not edit by hand.",
        "",
    ]
    lines.extend(f"- `{entry.module}`: {entry.summary.replace('`', '')}" for entry in entries("report"))
    return "\n".join(lines) + "\n"


def _counts() -> dict[str, int]:
    """How many entry points of each kind. The answer to how many doc functions we have."""
    return {kind: sum(1 for entry_kind in ALL.values() if entry_kind == kind) for kind in KINDS}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=[*KINDS], help="only one kind of entry point")
    parser.add_argument("--count", action="store_true", help="print kind counts instead of the table")
    parser.add_argument("--markdown", action="store_true", help="print the checked-in reporters page")
    args = parser.parse_args(argv)
    if args.markdown:
        print(_reporters_page(), end="")
        return 0
    if args.count:
        print(" ".join(f"{kind}={total}" for kind, total in _counts().items()))
        return 0
    print(_report(args.kind))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
