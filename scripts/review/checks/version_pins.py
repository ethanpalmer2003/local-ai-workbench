"""Exact pins need a documented reason.

A pin freezes a dependency, plugin, tool receipt or corpus revision. This check finds exact pins
in maintained manifests and local uv receipts. Every pin must have a row in `notes/PINS.md`
with a non-empty reason, and every row there must still match a live pin.
"""

import argparse
import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement

from scripts.config import project_config as project_cfg
from scripts.review.core.reuse import MAX_REPORTED
from scripts.shared.file_sets import tracked_files
from scripts.shared.section_output import emit_capped

PINS_DOC = Path("notes/PINS.md")
NPM_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
NPM_EXACT = re.compile(r"^v?\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
PINNED_REF = re.compile(r"^(?:[0-9a-fA-F]{7,40}|v?\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.-]+)?)$")
SHA = re.compile(r"^[0-9a-fA-F]{7,64}$")
PACKAGE_FIELD = re.compile(r'"package"\s*:\s*"((?:[^"\\]|\\.)*)"')
QUOTED_GITHUB = re.compile(r'"((?:[^"\\]|\\.)*github:(?:[^"\\]|\\.)*)"')
REQUIREMENT_PREFIX = ("requirements", "constraints")


@dataclass(frozen=True)
class Pin:
    """One exact pin as `where` and its normalized `pin` text."""

    where: str
    pin: str


@dataclass(frozen=True)
class PinEntry:
    """One reason row from the pins document."""

    where: str
    pin: str
    reason: str


def _requirement_pin(text: str) -> str | None:
    """The normalized requirement when its specifier carries an exact `==` or `===` pin."""
    try:
        requirement = Requirement(text.strip())
    except InvalidRequirement:
        return None
    exact = sorted(f"{spec.operator}{spec.version}" for spec in requirement.specifier if spec.operator in {"==", "==="})
    if not exact:
        return None
    extras = f"[{','.join(sorted(requirement.extras))}]" if requirement.extras else ""
    return f"{requirement.name}{extras}{','.join(exact)}"


def _looks_pinned_ref(value: str) -> bool:
    """A git-ish reference that names a commit or version rather than a moving branch."""
    return bool(PINNED_REF.fullmatch(value.strip()))


def _npm_pin(name: str, spec: str) -> str | None:
    """An npm dependency spec that freezes an exact version or an explicit ref."""
    value = spec.strip()
    if value.startswith("="):
        value = value[1:].strip()
    if NPM_EXACT.fullmatch(value):
        return f"{name}@{value}"
    if "#" in value and _looks_pinned_ref(value.rsplit("#", 1)[1]):
        return f"{name}@{value}"
    return None


def _plugin_pin(spec: str) -> str | None:
    """A plugin package spec pinned to a commit or version."""
    value = spec.strip()
    if value.startswith("github:"):
        tail = value[len("github:") :]
        for separator in ("#", "@"):
            if separator in tail and _looks_pinned_ref(tail.rsplit(separator, 1)[1]):
                return value
        return None
    match = re.match(r"^(?:@[^/]+/)?[^@]+@(.+)$", value)
    if match and _looks_pinned_ref(match.group(1)):
        return value
    return None


def _read_text(path: Path) -> str | None:
    """File text, or None when the file cannot be decoded."""
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None


def _strings(value: object) -> list[str]:
    """String entries from one manifest list."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _json_object(path: Path) -> dict[str, object] | None:
    """One parsed JSON object, or None when the file is absent, invalid or not an object."""
    text = _read_text(path)
    if text is None:
        return None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _pyproject_pins(path: Path, relative: str) -> list[Pin]:
    """Exact pins in pyproject dependency and optional-dependency lists."""
    text = _read_text(path)
    if text is None:
        return []
    try:
        payload = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return []
    groups: list[object] = []
    project = payload.get("project")
    if isinstance(project, dict):
        groups.append(project.get("dependencies"))
        optional = project.get("optional-dependencies")
        if isinstance(optional, dict):
            groups.extend(optional.values())
    dependency_groups = payload.get("dependency-groups")
    if isinstance(dependency_groups, dict):
        groups.extend(dependency_groups.values())
    found: list[Pin] = []
    for group in groups:
        for requirement in _strings(group):
            pin = _requirement_pin(requirement)
            if pin is not None:
                found.append(Pin(relative, pin))
    return found


def _requirements_file_pins(path: Path, relative: str) -> list[Pin]:
    """Exact pins in a requirements or constraints text file."""
    text = _read_text(path)
    if text is None:
        return []
    found: list[Pin] = []
    for raw in text.splitlines():
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith(("#", "-")):
            continue
        pin = _requirement_pin(line)
        if pin is not None:
            found.append(Pin(relative, pin))
    return found


def _package_json_pins(path: Path, relative: str) -> list[Pin]:
    """Exact dependency pins in one npm package manifest."""
    payload = _json_object(path)
    if payload is None:
        return []
    found: list[Pin] = []
    for section_name in NPM_SECTIONS:
        section = payload.get(section_name)
        if not isinstance(section, dict):
            continue
        for name, spec in section.items():
            if isinstance(name, str) and isinstance(spec, str):
                pin = _npm_pin(name, spec)
                if pin is not None:
                    found.append(Pin(relative, pin))
    return found


def _jsonc_pins(path: Path, relative: str) -> list[Pin]:
    """Pinned plugin references in one JSONC config."""
    text = _read_text(path)
    if text is None:
        return []
    found: list[Pin] = []
    raw_values = [match.group(1) for match in PACKAGE_FIELD.finditer(text)]
    raw_values.extend(match.group(1) for match in QUOTED_GITHUB.finditer(text))
    for raw in raw_values:
        try:
            value = json.loads(f'"{raw}"')
        except json.JSONDecodeError:
            continue
        if not isinstance(value, str):
            continue
        pin = _plugin_pin(value)
        if pin is not None:
            found.append(Pin(relative, pin))
    return found


def _revision_pins(path: Path, relative: str) -> list[Pin]:
    """A top-level JSON revision that pins a corpus or source snapshot."""
    payload = _json_object(path)
    if payload is None:
        return []
    revision = payload.get("revision")
    if not isinstance(revision, str) or not SHA.fullmatch(revision):
        return []
    corpus = payload.get("corpus")
    name = corpus if isinstance(corpus, str) and corpus else "revision"
    return [Pin(relative, f"{name}@{revision}")]


def _receipt_requirement(entry: object) -> tuple[str, str] | None:
    """The package name and normalized pin from one uv receipt requirement entry."""
    if isinstance(entry, str):
        pin = _requirement_pin(entry)
        if pin is None:
            return None
        return pin.split("[", 1)[0].split("=", 1)[0], pin
    if not isinstance(entry, dict):
        return None
    name = entry.get("name")
    if not isinstance(name, str) or not name:
        return None
    extras = entry.get("extras")
    extra_text = ""
    if isinstance(extras, list) and all(isinstance(item, str) for item in extras):
        extra_text = f"[{','.join(extras)}]"
    specifier = entry.get("specifier")
    spec_text = specifier if isinstance(specifier, str) else ""
    pin = _requirement_pin(f"{name}{extra_text}{spec_text}")
    return None if pin is None else (name, pin)


def _uv_receipt_pins(tools_dir: Path) -> list[Pin]:
    """Exact uv tool requirements from local receipt files."""
    found: list[Pin] = []
    for receipt in sorted(tools_dir.glob("*/uv-receipt.toml")):
        text = _read_text(receipt)
        if text is None:
            continue
        try:
            payload = tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            continue
        tool = payload.get("tool")
        if not isinstance(tool, dict):
            continue
        requirements = tool.get("requirements")
        if not isinstance(requirements, list):
            continue
        for entry in requirements:
            resolved = _receipt_requirement(entry)
            if resolved is not None:
                name, pin = resolved
                found.append(Pin(f"uv-tool:{name}", pin))
    return found


def _file_pins(path: Path, relative: str) -> list[Pin]:
    """Every pin detector that applies to one tracked file."""
    name = path.name.lower()
    if relative == "pyproject.toml":
        return _pyproject_pins(path, relative)
    if name.endswith(".txt") and name.startswith(REQUIREMENT_PREFIX):
        return _requirements_file_pins(path, relative)
    if name == "package.json":
        return _package_json_pins(path, relative)
    if path.suffix.lower() == ".jsonc":
        return _jsonc_pins(path, relative)
    if path.suffix.lower() == ".json":
        return _revision_pins(path, relative)
    return []


def _tracked_pins(root: Path | None = None, tools_dir: Path | None = None) -> list[Pin]:
    """Every exact pin in tracked config plus local uv tool receipts."""
    base = project_cfg.BASE_DIR if root is None else root
    receipts = project_cfg.TOOL_UV_TOOLS_DIR if tools_dir is None else tools_dir
    found: list[Pin] = []
    for path in tracked_files():
        try:
            relative = path.relative_to(base).as_posix()
        except ValueError:
            continue
        found.extend(_file_pins(path, relative))
    found.extend(_uv_receipt_pins(receipts))
    return sorted(set(found), key=lambda item: (item.where, item.pin))


def documented_pins(path: Path | None = None) -> list[PinEntry]:
    """Reason rows from the pins document."""
    target = project_cfg.BASE_DIR / PINS_DOC if path is None else path
    text = _read_text(target)
    if text is None:
        return []
    entries: list[PinEntry] = []
    header_seen = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip().strip("`") for cell in stripped.strip("|").split("|")]
        if len(cells) != 3:
            continue
        if [cell.lower() for cell in cells] == ["pin", "where", "reason"]:
            header_seen = True
            continue
        if not header_seen or all(set(cell) <= {"-", ":", " "} for cell in cells):
            continue
        entries.append(PinEntry(cells[1], cells[0], cells[2]))
    return entries


def _pin_issues(pins: list[Pin], entries: list[PinEntry]) -> list[str]:
    """Findings for undocumented pins, empty reasons, duplicates and stale rows."""
    issues: list[str] = []
    reasons: dict[tuple[str, str], str] = {}
    counts: dict[tuple[str, str], int] = {}
    for entry in entries:
        key = (entry.where, entry.pin)
        counts[key] = counts.get(key, 0) + 1
        reasons[key] = entry.reason.strip()
    for (where, pin), count in sorted(counts.items()):
        if count > 1:
            issues.append(f"{PINS_DOC.as_posix()}: duplicate reason rows for {pin} at {where}")
    live = {(item.where, item.pin) for item in pins}
    for item in pins:
        key = (item.where, item.pin)
        if key not in reasons:
            issues.append(f"{item.where}: pin {item.pin} has no reason in {PINS_DOC.as_posix()}")
        elif not reasons[key]:
            issues.append(f"{PINS_DOC.as_posix()}: pin {item.pin} at {item.where} has an empty reason")
    for entry in entries:
        if (entry.where, entry.pin) not in live:
            issues.append(f"{PINS_DOC.as_posix()}: pin {entry.pin} at {entry.where} matches no current pin")
    return issues


def _scan() -> list[str]:
    """Every current pin and documentation finding."""
    return _pin_issues(_tracked_pins(), documented_pins())


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    pins = _tracked_pins()
    entries = documented_pins()
    found = _pin_issues(pins, entries)
    if found:
        emit_capped(found, MAX_REPORTED)
        print(f"[FAIL] Version pins: {len(found)} finding(s); document each reason in {PINS_DOC.as_posix()}")
        return 1
    print(f"[OK] Version pins: {len(pins)} pinned, {len(entries)} documented")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
