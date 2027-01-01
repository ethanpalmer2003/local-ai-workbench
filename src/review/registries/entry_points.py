"""Every runnable entry point under tools/ and review/: what it is for, kept current by test."""

import argparse
import ast
from dataclasses import dataclass
from pathlib import Path

from src.review.core.config import REVIEW
from src.shared.io.generated_page import metadata_lines
from src.shared.tables import render_table

ALL: dict[str, str] = {
    "src.review": "check",
    "src.review.audit.package_audit": "check",
    "src.review.checks.style.annotations": "check",
    "src.review.checks.style.bare_any": "check",
    "src.review.checks.style.comments": "check",
    "src.review.checks.dead_code": "check",
    "src.review.checks.docs": "check",
    "src.review.checks.style.dynamic_imports": "check",
    "src.review.checks.style.expression": "check",
    "src.review.checks.workbench.frontend_wiring": "check",
    "src.review.checks.style.json_boundaries": "check",
    "src.review.audit.import_floors": "check",
    "src.review.registries.hardcoded_paths": "check",
    "src.review.audit.inventory_code": "check",
    "src.review.checks.layout": "check",
    "src.review.checks.message_durability": "check",
    "src.review.checks.style.line_length": "check",
    "src.review.checks.model_references": "check",
    "src.review.checks.per_file_fetches": "check",
    "src.review.checks.network_timeouts": "check",
    "src.review.checks.style.nested_calls": "check",
    "src.review.checks.overlay_access": "check",
    "src.review.checks.owned_tokens": "check",
    "src.review.checks.platform_boundaries": "check",
    "src.review.audit.package_markers": "check",
    "src.review.checks.style.semicolons": "check",
    "src.review.checks.similarity": "check",
    "src.review.checks.prose.spellings": "check",
    "src.review.checks.prose.technical_writing": "check",
    "src.review.checks.style.type_casts": "check",
    "src.review.checks.workbench.typescript": "check",
    "src.review.checks.version_pins": "check",
    "src.review.registries.taxonomies": "check",
    "src.review.checks.prose.typography": "check",
    "src.review.checks.prose.unslop": "check",
    "src.review.checks.style.walrus": "check",
    "src.review.audit.windows.yaml_style": "check",
    "src.review.tools.atomic_writes": "report",
    "src.review.tools.engineering_balance": "report",
    "src.review.tools.format_py": "act",
    "src.review.tools.format_staged": "act",
    "src.review.registries.gate_times": "report",
    "src.review.tools.handoff": "generate",
    "src.review.registries.limits": "report",
    "src.review.registries.codecharta": "report",
    "src.review.registries.entry_points": "report",
    "src.review.registries.exceptions": "check",
    "src.review.registries.index_status": "report",
    "src.review.registries.jscpd_report": "check",
    "src.review.registries.manual_gates": "report",
    "src.review.registries.navigation": "generate",
    "src.review.registries.work_queues": "report",
    "src.review.output_lines": "check",
    "src.review.tools.commit_hooks": "act",
    "src.review.tools.hook_timing": "act",
    "src.review.tools.commit_privacy": "check",
    "src.review.tools.ensure_hooks": "act",
    "src.review.tools.one_way": "check",
    "src.review.registries.restrictions": "report",
    "src.review.tools.payload_boundaries": "report",
    "src.review.tools.ruff_ignores": "report",
    "src.review.tools.test_coupling": "check",
    "src.review.tools.tree_sizes": "report",
    "src.review.tools.wrapper_audit": "report",
    "src.review.voice_references": "report",
    "src.tools.reporting.asr_engines": "generate",
    "src.tools.reporting.capability_matrix": "generate",
    "src.tools.reporting.default_stack": "generate",
    "src.tools.maintenance.batch_commands": "generate",
    "src.tools.maintenance.cleanup": "act",
    "src.tools.maintenance.local_state": "check",
    "src.tools.reporting.engine_roster": "generate",
    "src.tools.reporting.evidence_ladder": "generate",
    "src.tools.reporting.harness_coverage": "generate",
    "src.tools.harness_smoke": "check",
    "src.tools.reporting.language_matrix": "generate",
    "src.review.audit.local.local_work": "report",
    "src.review.audit.mirror_audit": "check",
    "src.review.audit.cohesion_audit": "check",
    "src.review.audit.locate_files": "report",
    "src.review.audit.option_sprawl": "check",
    "src.review.audit.windows.trash_inventory": "report",
    "src.review.audit.windows.external_assets": "report",
    "src.tools.land": "act",
    "src.tools.reporting.model_memory": "report",
    "src.tools.reporting.model_support": "report",
    "src.review.audit.windows.low_integrity": "report",
    "src.review.audit.general_specific_audit": "check",
    "src.review.audit.duplicate_tests": "check",
    "src.review.audit.docstrings": "check",
    "src.review.checks.prose.commit_message": "check",
    "src.review.checks.prose.prose_economy": "check",
    "src.review.checks.skip_policy": "check",
    "src.review.audit.generated_files": "report",
    "src.review.audit.generalization_audit": "report",
    "src.review.audit.kind_audit": "report",
    "src.review.audit.minimality_audit": "report",
    "src.review.audit.uncited_numbers": "check",
    "src.review.audit.visibility_audit": "check",
    "src.tools.maintenance.framework_admin": "act",
    "src.tools.maintenance.model_admin": "act",
    "src.tools.maintenance.strata_pack_admin": "act",
    "src.tools.probe_runner": "act",
    "src.tools.maintenance.python_upgrade": "check",
    "src.tools.refresh_index": "act",
    "src.tools.maintenance.rename_path": "act",
    "src.tools.maintenance.rewrite_imports": "act",
    "src.tools.maintenance.rewrite_model_paths": "act",
    "src.review.audit.windows.rocm_inventory": "report",
    "src.review.audit.specific_regressions": "check",
    "src.review.audit.model_lookups": "check",
    "src.tools.reporting.sample_code": "generate",
    "src.tools.stage_runner": "act",
    "src.tools.maintenance.state_cleanup": "act",
    "src.tools.maintenance.sync_python_env": "act",
    "src.tools.maintenance.sync_repo": "act",
    "src.tools.maintenance.workbench_autostart": "act",
    "src.review.audit.windows.strata_profile": "report",
    "src.tools.reporting.yaml_table": "report",
    "src.tools.input.get_tts_voices": "act",
    "src.tools.input.split_from_csv": "act",
    "src.tools.input.tune_silence": "report",
}

ROOTS = (REVIEW.tools_root, REVIEW.review_root)

KINDS = ("report", "check", "generate", "act")


@dataclass(frozen=True)
class EntryPoint:
    module: str
    kind: str
    summary: str


def _dotted(path: Path) -> str:
    """The -m name for a file under src/: review/__main__.py runs as src.review."""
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
            has_main = any(isinstance(node, ast.FunctionDef) and node.name == "main" for node in ast.walk(tree))
            assigns_main = any(
                isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == "main" for target in node.targets)
                for node in tree.body
            )
            if has_main or assigns_main:
                found.add(_dotted(path))
    return sorted(found)


def _source(module: str) -> Path | None:
    """The file behind a dotted name. Scripts.review runs as its __main__ module."""
    if module == "src.review":
        module = "src.review.__main__"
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
        *metadata_lines(
            "src.review.registries.entry_points --kind report --markdown",
            "Index reporting entry points with their one-line summaries.",
            "The report entries in `src/review/registries/entry_points.py` and each module's first docstring line.",
        ),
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
