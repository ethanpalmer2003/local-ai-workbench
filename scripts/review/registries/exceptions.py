"""Count audit exceptions by kind: baselines, reasoned exemptions and allowlists.

Each family reads its live entries from the owning module or baseline file, so this inventory cannot
restate a stale copy. Directory scan exclusions that define a check's default scope are not counted.
"""

import argparse
from dataclasses import dataclass

from scripts.review.audit import cohesion_audit, general_specific_audit, import_floors, inventory_code
from scripts.review.audit.windows import yaml_style
from scripts.review.checks import docs, dynamic_imports, layout, overlay_access
from scripts.review.checks.prose import spellings
from scripts.review.checks.style import line_length, semicolons
from scripts.review.registries import hardcoded_paths, taxonomies
from scripts.review.tools import platform_audit, test_coupling
from scripts.shared.tables import render_table


@dataclass(frozen=True)
class ExceptionFamily:
    """One exception family: what kind, who covers it and how many live entries it holds."""

    kind: str
    name: str
    owner: str
    count: int
    detail: str = ""


def _baseline_families() -> list[ExceptionFamily]:
    semicolon = semicolons.load_baseline()
    edges = import_floors.load_baseline()
    coupling = test_coupling.load_baseline()
    return [
        ExceptionFamily(
            "baseline",
            "Semicolon baseline",
            "scripts/review/checks/style/semicolons.py",
            len(semicolon),
            f"{sum(semicolon.values())} accepted line(s)",
        ),
        ExceptionFamily(
            "baseline",
            "Import-floors baseline",
            "scripts/review/audit/import_floors.py",
            len(edges),
            "accepted crossing edge(s)",
        ),
        ExceptionFamily(
            "baseline",
            "Test-coupling baseline",
            "scripts/review/tools/test_coupling.py",
            len(coupling),
            f"{sum(coupling.values())} accepted signal(s)",
        ),
    ]


def _exemption_families() -> list[ExceptionFamily]:
    return [
        ExceptionFamily(
            "exemption",
            "Dynamic imports allowed",
            "scripts/review/checks/dynamic_imports.py",
            len(dynamic_imports.ALLOWED),
        ),
        ExceptionFamily(
            "exemption",
            "General-specific document exemptions",
            "scripts/review/audit/general_specific_audit.py",
            len(general_specific_audit.KNOWN_DOC_EXEMPTIONS),
        ),
        ExceptionFamily(
            "exemption",
            "General-specific code exemptions",
            "scripts/review/audit/general_specific_audit.py",
            len(general_specific_audit.KNOWN_CODE_EXEMPTIONS),
        ),
        ExceptionFamily(
            "exemption",
            "Taxonomy non-label exceptions",
            "scripts/review/registries/taxonomies.py",
            len(taxonomies.KNOWN_NON_LABELS),
        ),
        ExceptionFamily(
            "exemption",
            "Taxonomy intended overlaps",
            "scripts/review/registries/taxonomies.py",
            len(taxonomies.KNOWN_OVERLAPS),
        ),
    ]


def _allowlist_families() -> list[ExceptionFamily]:
    return [
        ExceptionFamily(
            "allowlist",
            "Hardcoded paths allowed",
            "scripts/review/registries/hardcoded_paths.py",
            len(hardcoded_paths.ALLOWED),
        ),
        ExceptionFamily(
            "allowlist",
            "Hardcoded path test subjects",
            "scripts/review/registries/hardcoded_paths.py",
            len(hardcoded_paths.TEST_SUBJECTS),
        ),
        ExceptionFamily(
            "allowlist",
            "Hardcoded path evidence prefixes",
            "scripts/review/registries/hardcoded_paths.py",
            len(hardcoded_paths.EVIDENCE_PREFIXES),
        ),
        ExceptionFamily(
            "allowlist",
            "Overlay self references",
            "scripts/review/checks/overlay_access.py",
            len(overlay_access.SELF_REFERENTIAL),
        ),
        ExceptionFamily(
            "allowlist",
            "Spelling self references",
            "scripts/review/checks/prose/spellings.py",
            len(spellings.SELF_REFERENTIAL),
        ),
        ExceptionFamily(
            "allowlist",
            "Tool-owned yml files",
            "scripts/review/audit/windows/yaml_style.py",
            len(yaml_style.TOOL_OWNED_YML),
        ),
        ExceptionFamily(
            "allowlist",
            "Platform skipped names",
            "scripts/review/tools/platform_audit.py",
            len(platform_audit.SKIP_NAMES),
        ),
        ExceptionFamily("allowlist", "Uncapped documents", "scripts/review/checks/docs.py", len(docs.UNCAPPED)),
        ExceptionFamily(
            "allowlist", "Model-name allowed paths", "scripts/review/checks/docs.py", len(docs.MODEL_NAME_ALLOWED)
        ),
        ExceptionFamily(
            "allowlist", "Markdown-name allowed names", "scripts/review/checks/docs.py", len(docs.MARKDOWN_NAME_ALLOWED)
        ),
        ExceptionFamily(
            "allowlist", "Root-markdown allowed names", "scripts/review/checks/docs.py", len(docs.ROOT_MARKDOWN_ALLOWED)
        ),
        ExceptionFamily(
            "allowlist", "Batch runs alone", "scripts/review/checks/layout.py", len(layout.BATCH_RUNS_ALONE)
        ),
        ExceptionFamily("allowlist", "Batch wrappers", "scripts/review/checks/layout.py", len(layout.BATCH_WRAPPERS)),
        ExceptionFamily("allowlist", "Root batches", "scripts/review/checks/layout.py", len(layout.ROOT_BATCHES)),
        ExceptionFamily(
            "allowlist",
            "Single-file layouts",
            "scripts/review/audit/inventory_code.py",
            len(inventory_code.SINGLE_FILE_LAYOUTS),
        ),
        ExceptionFamily(
            "allowlist", "Cohesion exempt files", "scripts/review/audit/cohesion_audit.py", len(cohesion_audit.EXEMPT)
        ),
        ExceptionFamily("allowlist", "Layout skipped names", "scripts/review/checks/layout.py", len(layout.NAME_SKIP)),
    ]


def _derived_families() -> list[ExceptionFamily]:
    accepted = line_length.accepted()
    return [
        ExceptionFamily(
            "derived",
            "Accepted long lines",
            "scripts/review/checks/style/line_length.py",
            sum(accepted.values()),
            f"template={accepted['template']} token={accepted['token']}",
        )
    ]


def _families() -> list[ExceptionFamily]:
    """Every registered exception family, read live from its owner."""
    return [*_baseline_families(), *_exemption_families(), *_allowlist_families(), *_derived_families()]


def _totals(rows: list[ExceptionFamily]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for row in rows:
        totals[row.kind] = totals.get(row.kind, 0) + row.count
    return dict(sorted(totals.items()))


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    rows = _families()
    print(
        render_table(
            [[row.kind, row.name, row.owner, str(row.count), row.detail] for row in rows],
            ("kind", "family", "owner", "count", "detail"),
        )
    )
    totals = _totals(rows)
    summary = ", ".join(f"{kind}={count}" for kind, count in totals.items())
    print(f"[OK] Exceptions: {len(rows)} family(ies), {sum(totals.values())} entry(ies): {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
