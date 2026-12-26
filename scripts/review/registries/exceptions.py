"""Inventory and approval gate for audit exceptions.

Every exception family reads its live entries from the owning module or baseline file, so the
inventory cannot restate a stale copy. Existing families are frozen in approved-exceptions.json.
the gate fails when a family is added, removed, renamed or its count changes until the snapshot is
explicitly refreshed with owner approval. Directory scan exclusions that define a check's default
scope are not counted.
"""

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

from scripts.review.audit import cohesion_audit, general_specific_audit, import_floors, inventory_code
from scripts.review.audit.windows import yaml_style
from scripts.review.checks import docs, layout, overlay_access, version_pins
from scripts.review.checks.prose import spellings
from scripts.review.checks.style import dynamic_imports, line_length
from scripts.review.registries import hardcoded_paths, taxonomies
from scripts.review.tools import platform_audit, test_coupling
from scripts.shared import consent
from scripts.shared.tables import render_table

APPROVED_PATH = Path(__file__).with_name("approved-exceptions.json")
APPROVED_RULE = "New or expanded audit exceptions need explicit user approval before this snapshot changes."


@dataclass(frozen=True)
class ExceptionFamily:
    """One exception family: what kind, who covers it, how many live entries it holds and why."""

    kind: str
    name: str
    owner: str
    count: int
    detail: str


def _baseline_families() -> list[ExceptionFamily]:
    edges = import_floors.load_baseline()
    coupling = test_coupling.load_baseline()
    return [
        ExceptionFamily(
            "baseline",
            "Import-floors baseline",
            "scripts/review/audit/import_floors.py",
            len(edges),
            "accepted existing crossing edges; new crossing edges fail",
        ),
        ExceptionFamily(
            "baseline",
            "Test-coupling baseline",
            "scripts/review/tools/test_coupling.py",
            len(coupling),
            f"{sum(coupling.values())} accepted signal(s); new coupling fails",
        ),
    ]


def _exemption_families() -> list[ExceptionFamily]:
    return [
        ExceptionFamily(
            "exemption",
            "Dynamic imports allowed",
            "scripts/review/checks/style/dynamic_imports.py",
            len(dynamic_imports.ALLOWED),
            "loaders that cannot use a static import; each entry states why",
        ),
        ExceptionFamily(
            "exemption",
            "Documented version pins",
            "scripts/review/checks/version_pins.py",
            len(version_pins.documented_pins()),
            "version pins documented in their owning guide",
        ),
        ExceptionFamily(
            "exemption",
            "General-specific document exemptions",
            "scripts/review/audit/general_specific_audit.py",
            len(general_specific_audit.KNOWN_DOC_EXEMPTIONS),
            "documented terms that name a concrete case on purpose",
        ),
        ExceptionFamily(
            "exemption",
            "General-specific code exemptions",
            "scripts/review/audit/general_specific_audit.py",
            len(general_specific_audit.KNOWN_CODE_EXEMPTIONS),
            "module names that are concrete on purpose",
        ),
        ExceptionFamily(
            "exemption",
            "Taxonomy non-label exceptions",
            "scripts/review/registries/taxonomies.py",
            len(taxonomies.KNOWN_NON_LABELS),
            "identifiers registered as non-label exceptions with reasons",
        ),
        ExceptionFamily(
            "exemption",
            "Taxonomy intended overlaps",
            "scripts/review/registries/taxonomies.py",
            len(taxonomies.KNOWN_OVERLAPS),
            "shared labels intended by two registered taxonomies",
        ),
    ]


def _allowlist_families() -> list[ExceptionFamily]:
    return [
        ExceptionFamily(
            "allowlist",
            "Hardcoded paths allowed",
            "scripts/review/registries/hardcoded_paths.py",
            len(hardcoded_paths.ALLOWED),
            "files that own or define path literals",
        ),
        ExceptionFamily(
            "allowlist",
            "Hardcoded path test subjects",
            "scripts/review/registries/hardcoded_paths.py",
            len(hardcoded_paths.TEST_SUBJECTS),
            "test fixtures that exercise path handling",
        ),
        ExceptionFamily(
            "allowlist",
            "Hardcoded path evidence prefixes",
            "scripts/review/registries/hardcoded_paths.py",
            len(hardcoded_paths.EVIDENCE_PREFIXES),
            "historical evidence paths under test notes",
        ),
        ExceptionFamily(
            "allowlist",
            "Overlay self references",
            "scripts/review/checks/overlay_access.py",
            len(overlay_access.SELF_REFERENTIAL),
            "overlay module names its own files",
        ),
        ExceptionFamily(
            "allowlist",
            "Spelling self references",
            "scripts/review/checks/prose/spellings.py",
            len(spellings.SELF_REFERENTIAL),
            "spelling checker lists its own variant map",
        ),
        ExceptionFamily(
            "allowlist",
            "Tool-owned yml files",
            "scripts/review/audit/windows/yaml_style.py",
            len(yaml_style.TOOL_OWNED_YML),
            "YAML files owned by external tools outside the style rule",
        ),
        ExceptionFamily(
            "allowlist",
            "Platform skipped names",
            "scripts/review/tools/platform_audit.py",
            len(platform_audit.SKIP_NAMES),
            "cross-platform lock file outside OS-specific checks",
        ),
        ExceptionFamily(
            "allowlist",
            "Uncapped documents",
            "scripts/review/checks/docs.py",
            len(docs.UNCAPPED),
            "running lists and rule registers intentionally uncapped",
        ),
        ExceptionFamily(
            "allowlist",
            "Model-name allowed paths",
            "scripts/review/checks/docs.py",
            len(docs.MODEL_NAME_ALLOWED),
            "documents that intentionally name concrete model instances",
        ),
        ExceptionFamily(
            "allowlist",
            "Markdown-name allowed names",
            "scripts/review/checks/docs.py",
            len(docs.MARKDOWN_NAME_ALLOWED),
            "tool-mandated document filenames",
        ),
        ExceptionFamily(
            "allowlist",
            "Root-markdown allowed names",
            "scripts/review/checks/docs.py",
            len(docs.ROOT_MARKDOWN_ALLOWED),
            "root documents allowed for repository entry points",
        ),
        ExceptionFamily(
            "allowlist",
            "Batch runs alone",
            "scripts/review/checks/layout.py",
            len(layout.BATCH_RUNS_ALONE),
            "batch files that must run independently",
        ),
        ExceptionFamily(
            "allowlist",
            "Batch wrappers",
            "scripts/review/checks/layout.py",
            len(layout.BATCH_WRAPPERS),
            "guide-owned batch wrappers outside the batch tree",
        ),
        ExceptionFamily(
            "allowlist",
            "Root batches",
            "scripts/review/checks/layout.py",
            len(layout.ROOT_BATCHES),
            "approved root-level batch entry points",
        ),
        ExceptionFamily(
            "allowlist",
            "Single-file layouts",
            "scripts/review/audit/inventory_code.py",
            len(inventory_code.SINGLE_FILE_LAYOUTS),
            "purpose folders that legitimately hold one file",
        ),
        ExceptionFamily(
            "allowlist",
            "Cohesion exempt files",
            "scripts/review/audit/cohesion_audit.py",
            len(cohesion_audit.EXEMPT),
            "CodeCharta registry file authored as one generated mapping",
        ),
        ExceptionFamily(
            "allowlist",
            "Layout skipped names",
            "scripts/review/checks/layout.py",
            len(layout.NAME_SKIP),
            "directory names that define layout scan scope",
        ),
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


def _approved_document(rows: list[ExceptionFamily]) -> dict[str, object]:
    """The frozen inventory an approval refresh writes."""
    return {
        "schema": 1,
        "rule": APPROVED_RULE,
        "families": {row.name: {"kind": row.kind, "owner": row.owner, "count": row.count} for row in rows},
    }


def _load_approved(path: Path = APPROVED_PATH) -> dict[str, object] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    families = payload.get("families") if isinstance(payload, dict) else None
    return families if isinstance(families, dict) else None


def _write_approved(rows: list[ExceptionFamily], path: Path = APPROVED_PATH) -> None:
    path.write_text(json.dumps(_approved_document(rows), indent=2, sort_keys=True) + "\n", encoding="utf-8")


def approval_findings(rows: list[ExceptionFamily] | None = None, path: Path = APPROVED_PATH) -> list[str]:
    """Differences from the approved snapshot. new or expanded families need user approval."""
    live = _families() if rows is None else list(rows)
    expected = _load_approved(path)
    if expected is None:
        return [f"approved exception snapshot missing or invalid: {path}"]
    findings: list[str] = []
    live_names = {row.name for row in live}
    for row in live:
        previous = expected.get(row.name)
        if not isinstance(previous, dict):
            findings.append(f"{row.name}: new exception family needs explicit user approval")
            continue
        if previous.get("kind") != row.kind or previous.get("owner") != row.owner:
            findings.append(f"{row.name}: kind or owner changed; refresh the snapshot after review")
        previous_count = previous.get("count")
        if not isinstance(previous_count, int) or isinstance(previous_count, bool):
            findings.append(f"{row.name}: approved snapshot count is invalid")
        elif row.count != previous_count:
            if row.count > previous_count:
                findings.append(
                    f"{row.name}: grew {previous_count} -> {row.count}; new exceptions need explicit user approval"
                )
            else:
                findings.append(
                    f"{row.name}: shrank {previous_count} -> {row.count}; refresh the snapshot after verifying removal"
                )
    for name in sorted(set(expected) - live_names):
        findings.append(f"{name}: approved family no longer exists; refresh the snapshot after verifying removal")
    return findings


def _report(rows: list[ExceptionFamily]) -> None:
    print(
        render_table(
            [[row.kind, row.name, row.owner, str(row.count), row.detail] for row in rows],
            ("kind", "family", "owner", "count", "detail"),
        )
    )
    totals = _totals(rows)
    summary = ", ".join(f"{kind}={count}" for kind, count in totals.items())
    print(f"[OK] Exceptions: {len(rows)} family(ies), {sum(totals.values())} entry(ies): {summary}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approve", action="store_true", help="Rewrite the approved snapshot after user approval")
    consent.flag(parser)
    args = parser.parse_args(argv)
    rows = _families()
    if args.approve:
        if not consent.confirm("Rewrite the approved audit-exception snapshot", args.yes):
            print("[FAIL] Audit exceptions: approval was not confirmed")
            return 1
        _write_approved(rows)
        print(f"[OK] Approved exception snapshot updated: {len(rows)} family(ies)")
        return 0
    _report(rows)
    findings = approval_findings(rows)
    if findings:
        for finding in findings:
            print(f"[FAIL] {finding}")
        return 1
    print(f"[OK] Approved exception snapshot matches {len(rows)} family(ies)")
    return 0


def check_main(argv: list[str] | None = None) -> int:
    """Gate check: fail on any unapproved change to the exception inventory."""
    argparse.ArgumentParser(description="Verify audit exceptions against approved-exceptions.json").parse_args(argv)
    findings = approval_findings()
    if findings:
        print(f"[FAIL] Audit exceptions: {len(findings)} change(s) need review")
        for finding in findings:
            print(f"[FAIL] - {finding}")
        return 1
    print(f"[OK] Audit exceptions match the approved snapshot ({len(_families())} family(ies))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
