"""Reject needless quotes in authored YAML, so scalars stay plain unless syntax requires double quotes.

Single quotes never appear in authored YAML. A double-quoted scalar passes only when its plain
form would not round-trip to the same string. The .yml extension fails outside the tool-owned
names below, because .yaml is the registered extension and the two spellings parse identically.

names an external tool covers: each harness bundle names its cordis patch file with the .yml
suffix in package.json, and the desktop loader that reads it is not ours to probe
"""

from pathlib import Path

import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode

from scripts.review.registries import text_files
from scripts.shared import file_sets
from scripts.shared.section_output import emit_findings

YAML_SUFFIXES = {".yaml", ".yml"}
TOOL_OWNED_YML = frozenset(
    {
        "harness/auto-rag/cordis.patch.yml",
        "harness/guard-deep-scan/cordis.patch.yml",
        "harness/guard-launcher-scripts/cordis.patch.yml",
    }
)


def _plain_works(value: str) -> bool:
    """True when the value emits as a plain scalar that reads back as the same string."""
    try:
        emitted = yaml.dump(value, default_style="", width=1_000_000, allow_unicode=True)
        text = emitted.removesuffix("...\n").removesuffix("\n")
        loaded = yaml.safe_load(text)
    except yaml.YAMLError:
        return False
    return text == value and isinstance(loaded, str) and loaded == value


def _scalars(node: object, flow: bool = False):
    """Every scalar node under one composed document, with its flow context."""
    if isinstance(node, ScalarNode):
        yield node, flow
    elif isinstance(node, MappingNode):
        for key, item in node.value:
            yield from _scalars(key, flow or node.flow_style)
            yield from _scalars(item, flow or node.flow_style)
    elif isinstance(node, SequenceNode):
        for item in node.value:
            yield from _scalars(item, flow or node.flow_style)


def _scan(path: str, text: str) -> list[tuple[int, str]]:
    """Line and kind for every quote or extension this file should not carry."""
    findings: list[tuple[int, str]] = []
    if path.endswith(".yml") and path not in TOOL_OWNED_YML:
        findings.append((1, "yml extension; use .yaml"))
    try:
        documents = list(yaml.compose_all(text))
    except yaml.YAMLError:
        return [*findings, (1, "unparsable yaml")]
    for document in documents:
        if document is None:
            continue
        for node, flow in _scalars(document):
            line = node.start_mark.line + 1
            if node.style == "'":
                findings.append((line, "single-quoted scalar"))
            elif node.style == '"' and not flow and _plain_works(node.value):
                findings.append((line, "unnecessary double quotes"))
    return findings


def main(argv: list[str] | None = None) -> int:
    root, paths = text_files.text_check_targets(argv, __doc__)
    lines = [
        f"[FAIL] {path}:{number}: {kind}"
        for path in paths
        if Path(path).suffix.lower() in YAML_SUFFIXES
        for number, kind in _scan(path, file_sets.read_text(root / path, errors="ignore"))
    ]
    emit_findings(lines)
    print(f"[INFO] {len(lines)} yaml style finding(s); plain scalars, double quotes only where required")
    return 1 if lines else 0


if __name__ == "__main__":
    raise SystemExit(main())
