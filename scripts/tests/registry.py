"""The test classes the suite runs: test files are discovered, suite classes are listed."""

import ast
import importlib
import unittest
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, overload

from scripts.config import project_config as project_cfg

DISCOVERY_EXCLUSIONS = frozenset({"retired", "output"})
SUITE_REFERENCES: tuple[tuple[str, str], ...] = (
    ("scripts.tests.cases.speech.both.audiocpp.audio_comparison", "AudioComparison"),
    ("scripts.tests.cases.coding_agent.shared.framework_clients", "FrameworkClients"),
    ("scripts.tests.cases.koboldcpp.kobold_lite_streaming", "StreamingPatch"),
    ("scripts.tests.cases.suites.framework_update_additions", "FrameworkUpdateAdditions"),
    ("scripts.tests.cases.suites.framework_updates_cli", "FrameworkUpdateCli"),
    ("scripts.tests.cases.suites.framework_updates", "FrameworkUpdates"),
    ("scripts.tests.cases.suites.framework_updates_sources", "FrameworkUpdateSources"),
    ("scripts.tests.cases.suites.framework_update_archives", "FrameworkUpdateArchives"),
    ("scripts.tests.cases.suites.framework_builds", "FrameworkBuilds"),
    ("scripts.tests.cases.suites.framework_builds", "BuildStatusTests"),
    ("scripts.tests.cases.suites.frameworks_smoke", "DefaultPaths"),
    ("scripts.tests.cases.suites.frameworks_smoke", "DefaultPorts"),
    ("scripts.tests.cases.suites.frameworks_launch_commands", "LaunchCommands"),
    ("scripts.tests.cases.suites.frameworks_smoke", "StateAndReadiness"),
    ("scripts.tests.cases.suites.frameworks_smoke_proxy", "ProxyHTTP"),
    ("scripts.tests.cases.suites.launcher_behaviors", "LauncherBehaviors"),
    ("scripts.tests.cases.suites.frameworks_smoke", "RunTotals"),
    ("scripts.tests.cases.suites.hrx_fixes", "FixStateTests"),
    ("scripts.tests.cases.suites.shared_contracts", "SharedContracts"),
    ("scripts.tests.cases.suites.popularity", "PopularityTests"),
    ("scripts.tests.cases.suites.framework_updates_aged", "FrameworkUpdateAged"),
)


@dataclass(frozen=True)
class _TestReference:
    module: str
    qualname: str


def test_module(test_class: object) -> str:
    """The module name of a discovered reference or a real test class."""
    module = getattr(test_class, "module", None)
    return module if isinstance(module, str) else str(getattr(test_class, "__module__", ""))


def test_qualname(test_class: object) -> str:
    """The qualified class name of a discovered reference or a real test class."""
    qualname = getattr(test_class, "qualname", None)
    return qualname if isinstance(qualname, str) else str(getattr(test_class, "__qualname__", ""))


def test_module_name(path: Path) -> str:
    """The dotted module name a file under the repository is imported by."""
    relative = path.resolve().relative_to(project_cfg.BASE_DIR.resolve())
    return ".".join(relative.with_suffix("").parts)


def test_class_names(path: Path) -> list[str]:
    """Top-level classes in one test file whose base names a `TestCase`. Parsed, never imported."""
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    return [
        node.name
        for node in tree.body
        if isinstance(node, ast.ClassDef) and any("TestCase" in ast.unparse(base) for base in node.bases)
    ]


def _test_files() -> list[Path]:
    files = []
    for path in sorted(project_cfg.TEST_CASES_DIR.rglob("test_*.py")):
        if not any(part in DISCOVERY_EXCLUSIONS for part in path.parts):
            files.append(path)
    return files


@cache
def test_references() -> tuple[_TestReference, ...]:
    """Every test class as a module and name, parsed from source without importing the modules."""
    references = [
        _TestReference(test_module_name(path), name) for path in _test_files() for name in test_class_names(path)
    ]
    references.extend(_TestReference(module, name) for module, name in SUITE_REFERENCES)
    return tuple(references)


def discover_test_classes() -> tuple[type[unittest.TestCase], ...]:
    """Every class in `cases/**/test_*.py`, in file order, imported by the name its path gives."""
    found: list[type[unittest.TestCase]] = []
    for path in _test_files():
        names = test_class_names(path)
        if not names:
            continue
        module = importlib.import_module(test_module_name(path))
        found.extend(getattr(module, name) for name in names)
    return tuple(found)


def _suite_classes() -> tuple[type[unittest.TestCase], ...]:
    found: list[type[unittest.TestCase]] = []
    for module_name, name in SUITE_REFERENCES:
        value = getattr(importlib.import_module(module_name), name)
        if not isinstance(value, type) or not issubclass(value, unittest.TestCase):
            raise TypeError(f"Suite reference is not a test case: {module_name}.{name}")
        found.append(value)
    return tuple(found)


def resolve_test_classes(test_classes: Sequence[object]) -> tuple[type[unittest.TestCase], ...]:
    """Import selected references and return the real test classes."""
    resolved: list[type[unittest.TestCase]] = []
    for item in test_classes:
        if isinstance(item, _TestReference):
            value: object = getattr(importlib.import_module(item.module), item.qualname)
        else:
            value = item
        if not isinstance(value, type) or not issubclass(value, unittest.TestCase):
            raise TypeError(f"Test roster entry is not a test case: {item!r}")
        resolved.append(value)
    return tuple(resolved)


class _LazyClasses(Sequence[type[unittest.TestCase]]):
    """The complete test roster, importing every test module only when a full run needs it."""

    def __init__(self) -> None:
        self._loaded: tuple[type[unittest.TestCase], ...] | None = None

    def _load(self) -> tuple[type[unittest.TestCase], ...]:
        if self._loaded is None:
            self._loaded = discover_test_classes() + _suite_classes()
        return self._loaded

    @overload
    def __getitem__(self, index: int) -> type[unittest.TestCase]: ...

    @overload
    def __getitem__(self, index: slice) -> Sequence[type[unittest.TestCase]]: ...

    def __getitem__(self, index: int | slice) -> Any:
        return self._load()[index]

    def __len__(self) -> int:
        return len(self._load())

    def __iter__(self) -> Iterator[type[unittest.TestCase]]:
        return iter(self._load())


TEST_CLASSES: Sequence[type[unittest.TestCase]] = _LazyClasses()
