"""Report mirror folders across config, code, tests, frameworks and state, without moving anything."""

import argparse
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from src.config import project_config as project_cfg
from src.shared.tables import render_table

SPEECH_MEMBERS = ("speech/asr", "speech/both/audiocpp")
FRAMEWORK_GENERALS = frozenset({"llm", "speech", "coding_agent"})
SPEECH_BUCKETS = frozenset({"asr", "tts", "both"})
SPEECH_SPLIT_ALLOWED = frozenset({("benchmarks", "speech/both/audiocpp")})
SPEECH_BUCKET_OF = {
    "speech/asr": "asr",
    "speech/asr/audiocpp": "asr",
    "speech/tts/audiocpp": "tts",
    "speech/both/audiocpp": "both",
}
PURPOSE_ROOTS = ("config", "launchers", "download", "tests", "benchmarks", "frameworks", "models", "state")
SKIP_NAMES = frozenset({"__pycache__", "shared", "runtime", "models", "docs", "windows", "linux"})
TEST_PURPOSE_FOLDERS = frozenset({"media_inputs", "probes", "review", "suites"})


@dataclass(frozen=True)
class MirrorRow:
    component: str
    present: tuple[str, ...]
    missing: tuple[str, ...]


@dataclass(frozen=True)
class MirrorFinding:
    kind: str
    detail: str
    paths: tuple[str, ...] = field(default_factory=tuple)


def _top_level_keys(components: Mapping[str, object]) -> list[str]:
    tops = []
    for key in components:
        top = key.split("/")[0]
        if top not in tops:
            tops.append(top)
    return tops


def _children(root: Path) -> set[str]:
    if not root.is_dir():
        return set()
    return {path.name for path in root.iterdir() if path.is_dir() and path.name not in SKIP_NAMES}


def _present_paths(component: project_cfg.ComponentPaths, base: Path) -> dict[str, Path]:
    return {
        "config": component.config_dir,
        "launchers": component.launcher_dir,
        "download": base / "src" / "download" / "frameworks" / component.key,
        "tests": base / "src" / "tests" / "cases" / component.key,
        "benchmarks": base / "src" / "benchmarks" / component.key,
        "frameworks": component.framework_dir,
        "models": component.models_dir,
        "state": component.state_dir,
    }


def _row_for(key: str, components: Mapping[str, project_cfg.ComponentPaths], base: Path) -> MirrorRow:
    component = components[key]
    paths = _present_paths(component, base)
    present = tuple(name for name, path in paths.items() if path.is_dir())
    missing = tuple(name for name, path in paths.items() if not path.is_dir())
    return MirrorRow(component=key, present=present, missing=missing)


def _paths_for(key: str, components: Mapping[str, project_cfg.ComponentPaths], base: Path) -> dict[str, Path]:
    return _present_paths(components[key], base)


def _row_text(row: MirrorRow) -> tuple[str, ...]:
    cells = []
    for root in PURPOSE_ROOTS:
        cells.append("yes" if root in row.present else "-")
    return (row.component, *cells)


def _speech_row(components: Mapping[str, project_cfg.ComponentPaths], base: Path) -> MirrorRow:
    present: list[str] = []
    missing: list[str] = []
    for root in PURPOSE_ROOTS:
        hits = [
            member
            for member in SPEECH_MEMBERS
            if member in components and root in _row_for(member, components, base).present
        ]
        if hits:
            present.append(root)
        else:
            missing.append(root)
    return MirrorRow(component="speech", present=tuple(present), missing=tuple(missing))


def _declared_findings(
    by_key: dict[str, MirrorRow], components: Mapping[str, project_cfg.ComponentPaths], base: Path
) -> list[MirrorFinding]:
    """Top level components must match their declared mirrors exactly. Leaves inherit parents.

    The models and frameworks roots are exempt from the missing direction: install roots are
    gitignored and absent until the component is installed, so absence is a valid state there.
    """
    findings: list[MirrorFinding] = []
    for key, component in components.items():
        if "/" in key:
            continue
        row = by_key[key]
        declared = set(component.declared_mirrors)
        for root in sorted((declared - set(row.present)) - {"models", "frameworks"}):
            findings.append(
                MirrorFinding(
                    kind="missing mirror",
                    detail=f"{key} declares {root} but it is absent",
                    paths=(_paths_for(key, components, base)[root].relative_to(base).as_posix(),),
                )
            )
        for root in sorted(set(row.present) - declared):
            findings.append(
                MirrorFinding(
                    kind="undeclared mirror",
                    detail=f"{key} has {root} but does not declare it",
                    paths=(_paths_for(key, components, base)[root].relative_to(base).as_posix(),),
                )
            )
    return findings


def _shares_framework(
    key: str, component: project_cfg.ComponentPaths, components: Mapping[str, project_cfg.ComponentPaths]
) -> bool:
    """Whether a nested component deliberately reuses another component's framework install."""
    if component.framework_override is None:
        return False
    return any(
        other_key != key and other.framework_dir == component.framework_dir for other_key, other in components.items()
    )


def _framework_findings(components: Mapping[str, project_cfg.ComponentPaths], base: Path) -> list[MirrorFinding]:
    findings: list[MirrorFinding] = []
    for key, component in components.items():
        if _shares_framework(key, component, components):
            continue
        framework_rel = component.framework_dir.relative_to(project_cfg.FRAMEWORKS_DIR).as_posix()
        parts = framework_rel.split("/")
        if parts[0] == "speech":
            expected = SPEECH_BUCKET_OF.get(key)
            if expected is None:
                parts_key = key.split("/")
                expected = next(
                    (
                        SPEECH_BUCKET_OF["/".join(parts_key[:index])]
                        for index in range(len(parts_key), 0, -1)
                        if "/".join(parts_key[:index]) in SPEECH_BUCKET_OF
                    ),
                    "asr",
                )
            actual = parts[1] if len(parts) > 1 else ""
            if actual != expected:
                findings.append(
                    MirrorFinding(
                        kind="speech bucket",
                        detail=f"{key} installs under {component.framework_dir.relative_to(base).as_posix()}/, expected {expected}",
                        paths=(component.framework_dir.relative_to(base).as_posix(),),
                    )
                )
            continue
        framework_top = parts[0]
        kind = None
        if "/" in key and framework_top != key.split("/")[0]:
            kind = "framework moved"
        elif "/" not in key and "/" in framework_rel and framework_top not in FRAMEWORK_GENERALS:
            kind = "framework grouped"
        if kind:
            findings.append(
                MirrorFinding(
                    kind=kind,
                    detail=f"{key} installs under frameworks/{framework_top}/",
                    paths=(component.framework_dir.relative_to(base).as_posix(),),
                )
            )
    findings.extend(_speech_bucket_folder_findings(base, components))
    return findings


def _speech_bucket_folder_findings(
    base: Path, components: Mapping[str, project_cfg.ComponentPaths]
) -> list[MirrorFinding]:
    """Direct children of every speech root must be direction buckets."""
    findings: list[MirrorFinding] = []
    roots_seen: set[Path] = set()
    speech_keys = [key for key in components if key.startswith("speech/")]
    for key in speech_keys:
        paths = _paths_for(key, components, base)
        for root_name, root_path in paths.items():
            speech_root = None
            for ancestor in root_path.parents:
                if ancestor.name == "speech":
                    speech_root = ancestor
                    break
            if speech_root is None and root_name == "frameworks":
                speech_root = project_cfg.SPEECH_FRAMEWORK_ROOT
                if not speech_root.is_relative_to(base):
                    speech_root = base / speech_root.relative_to(project_cfg.BASE_DIR)
            if speech_root is None or speech_root in roots_seen or not speech_root.is_dir():
                continue
            roots_seen.add(speech_root)
            for child in sorted(speech_root.iterdir()):
                if child.is_dir() and child.name not in SPEECH_BUCKETS and child.name != "__pycache__":
                    findings.append(
                        MirrorFinding(
                            kind="speech bucket",
                            detail=f"{child.relative_to(base).as_posix()}/ is not an asr, tts or both bucket",
                            paths=(child.relative_to(base).as_posix(),),
                        )
                    )
    return findings


def _unregistered_findings(components: Mapping[str, project_cfg.ComponentPaths], base: Path) -> list[MirrorFinding]:
    findings: list[MirrorFinding] = []
    registered_tops = set(_top_level_keys(components))
    roots = {
        "config": project_cfg.CONFIG_DIR,
        "launchers": project_cfg.SRC_DIR / "launchers",
        "tests": project_cfg.TEST_CASES_DIR,
    }
    for root_name, folder_root0 in roots.items():
        folder_root = base / folder_root0.relative_to(project_cfg.BASE_DIR)
        for name in sorted(_children(folder_root)):
            if root_name == "tests" and name in TEST_PURPOSE_FOLDERS:
                continue
            if name not in registered_tops and name not in SKIP_NAMES:
                findings.append(
                    MirrorFinding(
                        kind="unregistered folder",
                        detail=f"{name} under {root_name} has no component",
                        paths=((folder_root / name).relative_to(base).as_posix(),),
                    )
                )
    return findings


def _speech_findings(
    by_key: dict[str, MirrorRow], components: Mapping[str, project_cfg.ComponentPaths], base: Path
) -> list[MirrorFinding]:
    findings: list[MirrorFinding] = []
    if "speech" not in by_key:
        return findings
    member_rows = [by_key[member] for member in SPEECH_MEMBERS if member in by_key]
    for root in PURPOSE_ROOTS:
        if root == "models":
            continue
        member_present = [row.component for row in member_rows if root in row.present]
        missing = [row.component for row in member_rows if root not in row.present]
        allowed = all((root, member) in SPEECH_SPLIT_ALLOWED for member in missing)
        if 0 < len(member_present) < len(member_rows) and not allowed:
            paths = tuple(
                _paths_for(member, components, base)[root].relative_to(base).as_posix()
                for member in member_present
                if member in components
            )
            findings.append(
                MirrorFinding(
                    kind="speech split",
                    detail=f"speech members split in {root}: {', '.join(member_present)} only",
                    paths=paths,
                )
            )
    return findings


def _findings(
    rows: list[MirrorRow], components: Mapping[str, project_cfg.ComponentPaths], base: Path
) -> list[MirrorFinding]:
    by_key = {row.component: row for row in rows}
    return [
        *_declared_findings(by_key, components, base),
        *_framework_findings(components, base),
        *_unregistered_findings(components, base),
        *_speech_findings(by_key, components, base),
    ]


def _rows(components: Mapping[str, project_cfg.ComponentPaths], base: Path) -> list[MirrorRow]:
    rows = [_row_for(key, components, base) for key in components]
    rows.append(_speech_row(components, base))
    return rows


def _print(rows: list[MirrorRow], findings: list[MirrorFinding]) -> None:
    if not findings:
        print(f"[OK] Mirror audit: {len(rows)} component(s), no inconsistencies")
        return
    headers = ("component", *PURPOSE_ROOTS)
    print(render_table([list(_row_text(row)) for row in rows], headers))
    print()
    print(
        render_table(
            [[item.kind, item.detail, ", ".join(item.paths) or "-"] for item in findings], ("kind", "detail", "paths")
        )
    )
    print(f"\n[INFO] Mirror audit: {len(findings)} inconsistency group(s) for decision.")


def _gate_findings(findings: list[MirrorFinding]) -> list[MirrorFinding]:
    """Every finding is a decided rule now. D3, D6 and D8 have been applied."""
    return list(findings)


def main(argv: list[str] | None = None) -> int:
    """Print the mirror matrix. Every finding fails unless --report is given."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print machine-readable rows")
    parser.add_argument("--report", action="store_true", help="report only and never fail")
    args = parser.parse_args(argv)
    base = project_cfg.BASE_DIR
    rows = _rows(project_cfg.COMPONENTS, base)
    findings = _findings(rows, project_cfg.COMPONENTS, base)
    if args.json:
        payload = {
            "rows": [
                {"component": row.component, "present": list(row.present), "missing": list(row.missing)} for row in rows
            ],
            "findings": [{"kind": item.kind, "detail": item.detail, "paths": list(item.paths)} for item in findings],
        }
        print(json.dumps(payload, indent=2))
    else:
        _print(rows, findings)
    return 1 if _gate_findings(findings) and not args.report else 0


if __name__ == "__main__":
    raise SystemExit(main())
