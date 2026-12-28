"""Optional AI workspace sections, loaded only when one of their checks runs.

The generic review core imports this module for the section table. The component-specific modules
behind these wrappers are imported inside each call, so a generic profile never loads the model,
launcher, folder or overlay policy from this repository.
"""

import importlib
from types import ModuleType

from scripts.review.core.config import REVIEW
from scripts.shared.section_output import emit_findings


def _load(name: str) -> ModuleType:
    """Load one component module on first use, keeping the generic profile free of it."""
    return importlib.import_module(name)


def layout_scoped(changed: list[str]) -> int:
    return _load("scripts.review.checks.layout").scoped(changed)


def layout_main() -> int:
    return _load("scripts.review.checks.layout").main()


def docs_main() -> int:
    return _load("scripts.review.checks.docs").main([])


def platform_boundaries_main() -> int:
    return _load("scripts.review.checks.platform_boundaries").main([])


def model_references_main() -> int:
    return _load("scripts.review.checks.model_references").main()


def model_sync_main() -> int:
    return _load("scripts.download.models.model_sync").main([])


def frontend_wiring_main() -> int:
    return _load("scripts.review.checks.workbench.frontend_wiring").main()


def owned_tokens_main(paths: list[str] | None) -> int:
    return _load("scripts.review.checks.owned_tokens").main([] if paths is None else paths)


def overlay_targets(python_files: list[str], existing: list[str]) -> list[str]:
    return _load("scripts.review.checks.overlay_access").targets(python_files, existing)


def overlay_access_main(paths: list[str] | None = None) -> int:
    return _load("scripts.review.checks.overlay_access").main([] if paths is None else paths)


def import_floors_main() -> int:
    return _load("scripts.review.audit.import_floors").main([])


def privacy_check(paths: list[str]) -> int:
    return _load("scripts.review.audit.private_scan").privacy_check(paths)


def inventory(counts: dict[str, int], paths: list[str] | None = None) -> int:
    return _load("scripts.review.audit.inventory_code").main(
        counts, None if paths is None else [REVIEW.root / path for path in paths]
    )


def hardcoded_paths_main(paths: list[str] | None = None) -> int:
    return _load("scripts.review.registries.hardcoded_paths").main([] if paths is None else paths)


def taxonomies_main(paths: list[str] | None = None) -> int:
    return _load("scripts.review.registries.taxonomies").main([] if paths is None else paths)


def timing_contract() -> int:
    audit_timing = _load("scripts.benchmarks.audit_timing")
    unreviewed = audit_timing.unreviewed()
    emit_findings(
        [
            f"{row['source']}: measures time without BenchmarkLifecycle; classify it in audit_timing"
            for row in unreviewed
        ]
    )
    if not unreviewed:
        print(f"[OK] Timing contract: {len(audit_timing.inventory())} module(s), every one classified")
    return 1 if unreviewed else 0


def local_state_main() -> int:
    return _load("scripts.tools.maintenance.local_state").main()


def visibility_main() -> int:
    return _load("scripts.review.audit.visibility_audit").main([])


def mirror_main() -> int:
    return _load("scripts.review.audit.mirror_audit").main([])


def cohesion_main(paths: list[str] | None = None) -> int:
    return _load("scripts.review.audit.cohesion_audit").main([] if paths is None else paths)


def one_way_main() -> int:
    return _load("scripts.review.tools.one_way").main([])


def general_specific_audit_main() -> int:
    return _load("scripts.review.audit.general_specific_audit").main([])


def specific_regressions_main() -> int:
    return _load("scripts.review.audit.specific_regressions").main([])


def model_lookups_main() -> int:
    return _load("scripts.review.audit.model_lookups").main([])


def test_duplicates_main() -> int:
    return _load("scripts.review.audit.duplicate_tests").main([])


def uncited_numbers_main() -> int:
    return _load("scripts.review.audit.uncited_numbers").main()


def message_durability_main() -> int:
    return _load("scripts.review.checks.message_durability").main([])


def test_coupling_main() -> int:
    return _load("scripts.review.tools.test_coupling").main([])
