"""The category systems the repo covers as data, so overlap and missed registrations are computed.

Every taxonomy names its code owner and reads its members from that owner. The gate also
discovers label-named module-level slug collections and string enums under `scripts/` outside
tests, so a new vocabulary fails until it is registered here or named in KNOWN_NON_LABELS. Kinds
follow docs/GENERATED-GROUPINGS.md. main() diffs every pair for shared members and keeps the
index's family table honest.
"""

import ast
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from scripts.benchmarks.shared.paths import Outcome
from scripts.benchmarks.speech.asr.coverage import coverage
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import project_config as project_cfg
from scripts.config.models import catalog, model_languages
from scripts.config.shared import deferred as parked
from scripts.config.shared import evidence_ladder, inference_engines, speech_delivery
from scripts.config.shared.test_plans import BACKEND_PROBES, LAUNCHER_TARGETS, TEST_SUITES
from scripts.config.speech.asr.file_profiles import ASR_FILE_PROFILES
from scripts.review.core.sources import check_parser
from scripts.review.registries import entry_points
from scripts.shared.file_sets import maintained_files
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import emit_findings
from scripts.tools.reporting import capability_matrix

GROUPINGS_INDEX = project_cfg.DOCS_DIR / "GENERATED-GROUPINGS.md"
ENTRY_POINTS_OWNER = (project_cfg.REGISTRIES_DIR / "entry_points.py").relative_to(project_cfg.BASE_DIR).as_posix()
VOCABULARY_NAME = re.compile(
    r"(?:^|_)(?:ACTIONS?|BACKENDS?|CATEGORIES|CATEGORY|CAUSES?|CHOICES?|CLASSES|CLASS|CLIENTS?|"
    r"ENGINES?|FAMILIES|FAMILY|KINDS?|LABELS?|LANGUAGES?|MODES?|OUTCOMES?|POLICIES|POLICY|"
    r"PROBES?|PROFILES?|REASONS?|ROLES?|RUNNERS?|SECTIONS?|STAGES?|STATES?|STATUSES|STATUS|"
    r"SUITES?|TARGETS?|TIERS?|TYPES?|WAITS?)$"
)
TOKEN = re.compile(r"^[a-z][a-z0-9_-]*$")
KNOWN_NON_LABELS: dict[tuple[str, str], str] = {
    ("scripts/config/models/packages.py", "MEDIA_CATEGORIES"): (
        "a subset of catalog categories, not a separate label vocabulary"
    ),
    ("scripts/download/models/metadata_summary.py", "NON_LANGUAGES"): (
        "an exclusion list of language metadata markers, not a label vocabulary"
    ),
    ("scripts/launchers/workbench/evidence_view.py", "FAILED_STATUSES"): (
        "benchmark output synonyms parsed by one adapter, not a vocabulary"
    ),
    ("scripts/launchers/workbench/evidence_view.py", "OK_STATUSES"): (
        "benchmark output synonyms parsed by one adapter, not a vocabulary"
    ),
    ("scripts/review/tools/ensure_hooks.py", "HOOK_TYPES"): ("git hook type names, not a label vocabulary"),
}


@dataclass(frozen=True)
class Taxonomy:
    """One category system: its kind, its owner, and its live members."""

    name: str
    kind: str
    owner: str
    members: frozenset[str]


@dataclass(frozen=True)
class Vocabulary:
    """One discovered candidate: its source location, name and members."""

    owner: str
    line: int
    name: str
    members: frozenset[str]


def build_taxonomies() -> dict[str, Taxonomy]:
    """Every known taxonomy, read from its owner."""
    rows = coverage()
    return {
        "Catalog category": Taxonomy(
            "Catalog category", "label", "scripts/config/models/catalog.py", frozenset(catalog.CATEGORIES)
        ),
        "Deferred": Taxonomy(
            "Deferred",
            "label",
            "scripts/config/shared/deferred.py",
            frozenset(item.value for item in parked.DeferredKind) | frozenset(item.value for item in parked.CauseKind),
        ),
        "Delivery mode": Taxonomy(
            "Delivery mode", "label", "scripts/config/shared/speech_delivery.py", frozenset(speech_delivery.MODES)
        ),
        "Engine status": Taxonomy(
            "Engine status",
            "label",
            "scripts/config/shared/inference_engines.py",
            frozenset(item.value for item in inference_engines.EngineStatus),
        ),
        "Engine build": Taxonomy(
            "Engine build",
            "label",
            "scripts/config/shared/inference_engines.py",
            frozenset(inference_engines.BUILD_KINDS),
        ),
        "Engine focus": Taxonomy(
            "Engine focus", "label", "scripts/config/shared/inference_engines.py", frozenset(inference_engines.FOCUSES)
        ),
        "Engine specificity": Taxonomy(
            "Engine specificity",
            "label",
            "scripts/config/shared/inference_engines.py",
            frozenset(inference_engines.SPECIFICITIES),
        ),
        "Engine support group": Taxonomy(
            "Engine support group",
            "selection",
            "scripts/launchers/workbench/engine_view.py",
            _declared_members("scripts/launchers/workbench/engine_view.py", "ENGINE_GROUPS"),
        ),
        "Fix state": Taxonomy(
            "Fix state",
            "label",
            "scripts/download/frameworks/llamacpp/hrx/fixes.py",
            _declared_members("scripts/download/frameworks/llamacpp/hrx/fixes.py", "FixState"),
        ),
        "Language tier": Taxonomy(
            "Language tier",
            "label",
            "scripts/config/models/model_languages.json",
            frozenset(
                key for row in model_languages.read_catalog()["models"] for key in (row.get("coverage_tiers") or {})
            ),
        ),
        "Run outcome": Taxonomy(
            "Run outcome", "label", "scripts/benchmarks/shared/paths.py", frozenset(item.value for item in Outcome)
        ),
        "Evidence rung": Taxonomy(
            "Evidence rung",
            "label",
            "scripts/config/shared/evidence_ladder.py",
            frozenset(item.value for item in evidence_ladder.Rung),
        ),
        "Evidence kind": Taxonomy(
            "Evidence kind",
            "label",
            "scripts/config/shared/evidence_ladder.py",
            frozenset(evidence_ladder.TASK_KINDS) | frozenset(evidence_ladder.CODING_KINDS),
        ),
        "Speech class": Taxonomy(
            "Speech class",
            "label",
            "scripts/config/models/catalog.py",
            frozenset(item.value for item in catalog.SpeechClass),
        ),
        "Test readiness": Taxonomy(
            "Test readiness",
            "label",
            "scripts/benchmarks/speech/asr/coverage.py",
            frozenset(row["status"] for row in rows),
        ),
        "Test runner": Taxonomy(
            "Test runner",
            "label",
            "scripts/benchmarks/speech/asr/coverage.py",
            frozenset(row["runner"] for row in rows),
        ),
        "Workflow profile": Taxonomy(
            "Workflow profile",
            "label",
            "scripts/config/launcher_profiles.py",
            frozenset(profile_cfg.PROFILE_REQUIREMENTS),
        ),
        "Test suite": Taxonomy(
            "Test suite", "check-run", "scripts/config/shared/test_plans.py", frozenset(TEST_SUITES)
        ),
        "Launcher target": Taxonomy(
            "Launcher target", "check-run", "scripts/config/shared/test_plans.py", frozenset(LAUNCHER_TARGETS)
        ),
        "Backend probe": Taxonomy(
            "Backend probe", "check-run", "scripts/config/shared/test_plans.py", frozenset(BACKEND_PROBES)
        ),
        "Budget class": Taxonomy(
            "Budget class",
            "check-run",
            "scripts/tools/reporting/capability_matrix.py",
            frozenset(capability.category for capability in capability_matrix.CAPABILITIES),
        ),
        "Capability section": Taxonomy(
            "Capability section",
            "check-run",
            "scripts/tools/reporting/capability_matrix.py",
            frozenset(capability.section for capability in capability_matrix.CAPABILITIES),
        ),
        "ASR engine": Taxonomy(
            "ASR engine",
            "selection",
            "scripts/benchmarks/speech/asr/coverage.py",
            frozenset(row["engine"] for row in rows) | frozenset(ASR_FILE_PROFILES),
        ),
        "ASR startup engine": Taxonomy(
            "ASR startup engine",
            "selection",
            "scripts/config/launcher_profiles.py",
            _declared_members("scripts/config/launcher_profiles.py", "AsrStartupEngine"),
        ),
        "Benchmark implementation mode": Taxonomy(
            "Benchmark implementation mode",
            "selection",
            "scripts/benchmarks/feature_impl/cases.py",
            _declared_members("scripts/benchmarks/feature_impl/cases.py", "MODES"),
        ),
        "Breeze parenthesis mode": Taxonomy(
            "Breeze parenthesis mode",
            "selection",
            "scripts/launchers/speech/both/audiocpp/tts_text_processing.py",
            _declared_members("scripts/launchers/speech/both/audiocpp/tts_text_processing.py", "BreezeParenMode"),
        ),
        "CJK language": Taxonomy(
            "CJK language",
            "selection",
            "scripts/benchmarks/language/framework_compare.py",
            _declared_members("scripts/benchmarks/language/framework_compare.py", "CJK_LANGUAGES"),
        ),
        "Coding agent client": Taxonomy(
            "Coding agent client",
            "selection",
            "scripts/benchmarks/coding_agent/shared/benchmark_agents.py",
            _declared_members("scripts/benchmarks/coding_agent/shared/benchmark_agents.py", "CLIENTS"),
        ),
        "Comparison backend": Taxonomy(
            "Comparison backend",
            "selection",
            "scripts/benchmarks/language/framework_compare.py",
            _declared_members("scripts/benchmarks/language/framework_compare.py", "BACKENDS"),
        ),
        "Console terminal launch mode": Taxonomy(
            "Console terminal launch mode",
            "selection",
            "scripts/config/launcher_base.py",
            _declared_members("scripts/config/launcher_base.py", "ConsoleTerminalLaunchMode"),
        ),
        "Existing service policy": Taxonomy(
            "Existing service policy",
            "selection",
            "scripts/config/launcher_base.py",
            _declared_members("scripts/config/launcher_base.py", "ExistingServicePolicy"),
        ),
        "Workbench launch mode": Taxonomy(
            "Workbench launch mode",
            "selection",
            "scripts/config/launcher_base.py",
            _declared_members("scripts/config/launcher_base.py", "WorkbenchLaunchMode"),
        ),
        "FreeHand window mode": Taxonomy(
            "FreeHand window mode",
            "selection",
            "scripts/config/launcher_base.py",
            _declared_members("scripts/config/launcher_base.py", "FreeHandWindowMode"),
        ),
        "Image mode": Taxonomy(
            "Image mode",
            "selection",
            "scripts/config/launcher_profiles.py",
            _declared_members("scripts/config/launcher_profiles.py", "IMAGE_MODES"),
        ),
        "Koboldcpp speech startup engine": Taxonomy(
            "Koboldcpp speech startup engine",
            "selection",
            "scripts/config/launcher_profiles.py",
            _declared_members("scripts/config/launcher_profiles.py", "KoboldcppSpeechStartupEngine"),
        ),
        "Framework target": Taxonomy(
            "Framework target",
            "selection",
            "scripts/config/shared/framework_taxonomy.py",
            _declared_members("scripts/config/shared/framework_taxonomy.py", "TARGETS"),
        ),
        "Launcher stage": Taxonomy(
            "Launcher stage",
            "selection",
            "scripts/config/shared/framework_taxonomy.py",
            _declared_members("scripts/config/shared/framework_taxonomy.py", "STAGE_PURPOSES"),
        ),
        "Practice language": Taxonomy(
            "Practice language",
            "selection",
            "scripts/config/launcher_profiles.py",
            _declared_members("scripts/config/launcher_profiles.py", "PRACTICE_LANGUAGES"),
        ),
        "Release type": Taxonomy(
            "Release type",
            "selection",
            "scripts/download/frameworks/update_types.py",
            _declared_members("scripts/download/frameworks/update_types.py", "ReleaseType"),
        ),
        "Service action": Taxonomy(
            "Service action",
            "selection",
            "scripts/launchers/workbench/actions.py",
            _declared_members("scripts/launchers/workbench/actions.py", "SERVICE_ACTIONS"),
        ),
        "Harness action": Taxonomy(
            "Harness action",
            "selection",
            "scripts/launchers/workbench/harness_defs.py",
            _declared_members("scripts/launchers/workbench/harness_defs.py", "START_ACTIONS"),
        ),
        "Service load mode": Taxonomy(
            "Service load mode",
            "selection",
            "scripts/launchers/shared/services/service_lifecycle.py",
            _declared_members("scripts/launchers/shared/services/service_lifecycle.py", "MODES"),
        ),
        "Service mode": Taxonomy(
            "Service mode",
            "selection",
            "scripts/config/launcher_base.py",
            _declared_members("scripts/config/launcher_base.py", "ServiceMode"),
        ),
        "Shared TTS streaming request chunk policy": Taxonomy(
            "Shared TTS streaming request chunk policy",
            "selection",
            "scripts/config/launcher_speech.py",
            _declared_members("scripts/config/launcher_speech.py", "SharedTtsStreamingRequestChunkPolicy"),
        ),
        "Shared TTS streaming request text mode": Taxonomy(
            "Shared TTS streaming request text mode",
            "selection",
            "scripts/config/launcher_speech.py",
            _declared_members("scripts/config/launcher_speech.py", "SharedTtsStreamingRequestTextMode"),
        ),
        "Shared TTS streaming request transport": Taxonomy(
            "Shared TTS streaming request transport",
            "selection",
            "scripts/config/launcher_speech.py",
            _declared_members("scripts/config/launcher_speech.py", "SharedTtsStreamingRequestTransport"),
        ),
        "Usage profile": Taxonomy(
            "Usage profile",
            "selection",
            "scripts/config/launcher_profiles.py",
            _declared_members("scripts/config/launcher_profiles.py", "USAGE_PROFILES"),
        ),
        "VAE decode mode": Taxonomy(
            "VAE decode mode",
            "selection",
            "scripts/config/comfyui/workflow_overrides.py",
            _declared_members("scripts/config/comfyui/workflow_overrides.py", "VAEDecode"),
        ),
        "Video VAE mode": Taxonomy(
            "Video VAE mode",
            "selection",
            "scripts/config/comfyui/workflow_overrides.py",
            _declared_members("scripts/config/comfyui/workflow_overrides.py", "VideoVAE"),
        ),
        "Entry-point kind": Taxonomy(
            "Entry-point kind", "entry", ENTRY_POINTS_OWNER, frozenset(entry_points.ALL.values())
        ),
        "Entry point": Taxonomy("Entry point", "entry", ENTRY_POINTS_OWNER, frozenset(entry_points.ALL)),
        "File set": Taxonomy(
            "File set", "entry", "scripts/shared/file_sets.py", frozenset({"maintained", "tracked", "text", "changed"})
        ),
    }


KNOWN_OVERLAPS: dict[frozenset[str], str] = {
    frozenset({"Catalog category", "Workflow profile"}): (
        "image names both the image model category and the workflow image profile"
    ),
    frozenset({"ASR engine", "ASR startup engine"}): "startup engines can name any covered ASR engine",
    frozenset({"CJK language", "Practice language"}): "ja is both a CJK benchmark language and a practice language",
    frozenset({"Catalog category", "Launcher stage"}): "asr, image, tts and video name model categories and stages",
    frozenset({"Comparison backend", "Launcher target"}): "practice is both a comparison backend and a launcher target",
    frozenset({"Deferred", "Release type"}): "build names parked build work and a framework release type",
    frozenset({"Delivery mode", "Shared TTS streaming request text mode"}): (
        "whole is both a delivery mode and a streaming text mode"
    ),
    frozenset(
        {"Koboldcpp speech startup engine", "Launcher target"}
    ): "audiocpp names a speech backend and a launcher target",
    frozenset({"Launcher stage", "Workflow profile"}): "image and video name launcher stages and workflow profiles",
    frozenset({"VAE decode mode", "Video VAE mode"}): "saved names both a VAE decode mode and a video VAE mode",
    frozenset({"Engine focus", "Engine specificity"}): (
        "generic names both cross-vendor focus and generic support scope"
    ),
    frozenset({"Engine focus", "Engine support group"}): (
        "generic names both cross-vendor focus and the generic support group"
    ),
    frozenset({"Engine specificity", "Engine support group"}): (
        "generic names both generic support scope and the generic support group"
    ),
}


def _literal_members(node: ast.expr, *, mapping_keys: bool = False) -> list[str] | None:
    """String members of a literal collection or frozenset()/tuple() call, else None."""
    collection = node
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {"frozenset", "tuple"}
        and len(node.args) == 1
    ):
        collection = node.args[0]
    if mapping_keys and isinstance(collection, ast.Dict) and collection.keys:
        values: list[str] = []
        for key in collection.keys:
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                values.append(key.value)
        if len(values) == len(collection.keys):
            return values
        return None
    if (
        isinstance(collection, (ast.Set, ast.List, ast.Tuple))
        and collection.elts
        and all(isinstance(item, ast.Constant) and isinstance(item.value, str) for item in collection.elts)
    ):
        return [
            item.value for item in collection.elts if isinstance(item, ast.Constant) and isinstance(item.value, str)
        ]
    return None


def _enum_class(node: ast.ClassDef) -> bool:
    """Whether a class declaration inherits an Enum type."""
    return any(
        (isinstance(base, ast.Name) and (base.id == "Enum" or base.id.endswith("Enum")))
        or (isinstance(base, ast.Attribute) and (base.attr == "Enum" or base.attr.endswith("Enum")))
        for base in node.bases
    )


def _enum_members(node: ast.ClassDef) -> list[str] | None:
    """String values of one Enum class, or None when it declares no string values."""
    values = [
        statement.value.value
        for statement in node.body
        if isinstance(statement, ast.Assign)
        and len(statement.targets) == 1
        and isinstance(statement.targets[0], ast.Name)
        and isinstance(statement.value, ast.Constant)
        and isinstance(statement.value.value, str)
    ]
    return values or None


def _statement_name(node: ast.stmt) -> str | None:
    """The name an assignment, annotated assignment or class binds, or None for another statement."""
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        return node.targets[0].id
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return node.target.id
    if isinstance(node, ast.ClassDef):
        return node.name
    return None


@cache
def _declared_members(owner: str, name: str) -> frozenset[str]:
    """The literal members of one owned constant or Enum, read from the owner's source."""
    path = project_cfg.BASE_DIR / owner
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if _statement_name(node) != name:
            continue
        if isinstance(node, ast.Assign):
            members = _literal_members(node.value, mapping_keys=True)
        elif isinstance(node, ast.AnnAssign):
            members = _literal_members(node.value, mapping_keys=True) if node.value is not None else None
        elif isinstance(node, ast.ClassDef) and _enum_class(node):
            members = _enum_members(node)
        else:
            continue
        if members is not None:
            return frozenset(members)
    raise KeyError(f"{owner} declares no literal vocabulary {name}")


def _source_vocabularies(owner: str, text: str) -> list[Vocabulary]:
    """Module-level slug collections and string enums declared in one source file."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    found: list[Vocabulary] = []
    for node in tree.body:
        name = _statement_name(node)
        if name is None:
            continue
        if isinstance(node, ast.ClassDef):
            if not _enum_class(node):
                continue
            members = _enum_members(node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            if node.value is None:
                continue
            if not (name.isupper() and not name.startswith("_") and VOCABULARY_NAME.search(name)):
                continue
            members = _literal_members(node.value)
        else:
            continue
        if members is None or len(members) < 2 or not all(TOKEN.fullmatch(member) for member in members):
            continue
        found.append(Vocabulary(owner, node.lineno, name, frozenset(members)))
    return found


def _discover_vocabularies(paths: list[Path] | None = None) -> list[Vocabulary]:
    """Every label vocabulary discovered under `scripts/` outside the tests tree."""
    found: list[Vocabulary] = []
    files = [path for path in maintained_files() if path.suffix == ".py"] if paths is None else paths
    for path in files:
        if path.suffix != ".py" or not path.is_relative_to(project_cfg.SCRIPTS_DIR):
            continue
        if path.is_relative_to(project_cfg.TESTS_DIR):
            continue
        owner = path.relative_to(project_cfg.BASE_DIR).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        found.extend(_source_vocabularies(owner, text))
    return sorted(found, key=lambda row: (row.owner, row.line, row.name))


def _unregistered(
    taxonomies: dict[str, Taxonomy],
    vocabularies: list[Vocabulary] | None = None,
    exceptions: dict[tuple[str, str], str] | None = None,
) -> list[Vocabulary]:
    """Discovered vocabularies with no owner-registered taxonomy covering them or named exception."""
    rows = _discover_vocabularies() if vocabularies is None else vocabularies
    exempt = KNOWN_NON_LABELS if exceptions is None else exceptions
    return [
        row
        for row in rows
        if (row.owner, row.name) not in exempt
        and not any(taxonomy.owner == row.owner and row.members <= taxonomy.members for taxonomy in taxonomies.values())
    ]


def _separator_issues(taxonomies: dict[str, Taxonomy]) -> list[str]:
    """Label and selection values use hyphens only. entry paths keep their source spelling."""
    return [
        f"{name} uses an underscore in label {member!r}"
        for name, tax in sorted(taxonomies.items())
        if tax.kind in {"label", "selection"}
        for member in sorted(tax.members)
        if "_" in member
    ]


def _overlapping(taxonomies: dict[str, Taxonomy]) -> list[tuple[str, str, frozenset[str]]]:
    """Taxonomy pairs sharing at least one member, minus the intended ones."""
    names = sorted(taxonomies)
    found = []
    for index, left in enumerate(names):
        for right in names[index + 1 :]:
            shared = taxonomies[left].members & taxonomies[right].members
            if shared and frozenset((left, right)) not in KNOWN_OVERLAPS:
                found.append((left, right, shared))
    return found


def _index_families(path: Path = GROUPINGS_INDEX) -> dict[str, int]:
    """The Family column of the groupings index with its first line, matching the label taxonomies.

    Only tables headed by a Family column count. Other tables on the page (mechanisms, specific
    scopes) carry their own first columns and are not label families.
    """
    families: dict[str, int] = {}
    in_family_table = False
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.startswith("| "):
            in_family_table = False
            continue
        first = line.split("|")[1].strip()
        if first == "Family":
            in_family_table = True
            continue
        if in_family_table and first and not set(first) <= set("-: "):
            families.setdefault(first, number)
    return families


def _index_drift(taxonomies: dict[str, Taxonomy], path: Path = GROUPINGS_INDEX) -> set[str]:
    """Families the index and the registry disagree on, in either direction."""
    labels = {name for name, taxonomy in taxonomies.items() if taxonomy.kind == "label"}
    return labels ^ set(_index_families(path))


def _family_drift_findings(taxonomies: dict[str, Taxonomy], path: Path = GROUPINGS_INDEX) -> list[str]:
    """One finding per drifted family, naming the registry file and the index file it disagrees between."""
    registry = display_path(Path(__file__))
    index = display_path(path)
    indexed = _index_families(path)
    findings = []
    for family in sorted(_index_drift(taxonomies, path)):
        candidate = taxonomies.get(family)
        owner = candidate.owner if candidate is not None and candidate.kind == "label" else "not in the code registry"
        if family in indexed:
            findings.append(
                f"{index}:{indexed[family]}: family drift: {family} is in the code registry or the index, "
                f"not both (registry: {registry} [{owner}]; index: {index}:{indexed[family]})"
            )
        else:
            findings.append(
                f"{registry}: family drift: {family} is in the code registry or the index, not both "
                f"(registry: {registry} [{owner}]; index: {index})"
            )
    return findings


def _stale_owners(taxonomies: dict[str, Taxonomy]) -> list[str]:
    """Owner strings that no longer resolve to a file. A registry that names a moved owner must fail."""
    return sorted(
        f"{name}: owner {taxonomy.owner} does not exist"
        for name, taxonomy in taxonomies.items()
        if not (project_cfg.BASE_DIR / taxonomy.owner).is_file()
    )


def main(argv: list[str] | None = None) -> int:
    """Diff every taxonomy pair and the index, and reject unregistered vocabularies and stale owners."""
    args = check_parser(__doc__, "Python files to check (default: every production module)").parse_args(argv)
    selected = [project_cfg.BASE_DIR / value for value in args.paths] if args.paths else None
    known = build_taxonomies()
    status = 0
    stale = _stale_owners(known)
    emit_findings(stale)
    if stale:
        print(f"[FAIL] {len(stale)} stale taxonomy owner(s)")
        status = 1
    for left, right, shared in _overlapping(known):
        owners = f"{known[left].owner} vs {known[right].owner}"
        print(f"[FAIL] {left} <-> {right} share {sorted(shared)} ({owners})")
        status = 1
    families = _family_drift_findings(known)
    emit_findings(families)
    if families:
        status = 1
    separators = _separator_issues(known)
    emit_findings([f"label separator: {line}" for line in separators])
    if separators:
        status = 1
    vocabularies = _discover_vocabularies(selected)
    missing = _unregistered(known, vocabularies)
    emit_findings(
        [
            f"{vocabulary.owner}:{vocabulary.line}: unregistered label vocabulary "
            f"{vocabulary.name} ({', '.join(sorted(vocabulary.members))})"
            for vocabulary in missing
        ]
    )
    if missing:
        print(f"[FAIL] {len(missing)} unregistered label vocabulary(ies)")
        status = 1
    if status:
        print(
            "[NEXT] register each vocabulary in build_taxonomies or KNOWN_NON_LABELS, "
            "record an intended overlap in KNOWN_OVERLAPS, or rename one side"
        )
        return 1
    print(
        f"[OK] {len(known)} taxonomies, {len(KNOWN_OVERLAPS)} intended overlap(s), "
        f"{len(vocabularies)} vocabularies covered, index matches"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
