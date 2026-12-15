"""One path and policy object for the review checks that do not depend on a component.

The default layout is the repository convention: `scripts/`, `scripts/tests/`, `notes/`, `.agents/`,
`bat/` and the workspace state directory. A repository that uses another layout builds the object once
and passes it on. Component-specific checks keep their own profile until the optional profile split lands.
"""

import os
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path

from scripts.config import project_config as project_cfg

DEFAULT_SUITE_RUNNERS = frozenset(
    {
        "tests/cases/suites/frameworks_smoke.py",
        "tests/cases/suites/live_frameworks.py",
        "tests/cases/suites/quick_validation.py",
    }
)

AI_SECTIONS = frozenset(
    {
        "layout",
        "local state",
        "docs",
        "single-owner tokens",
        "option sprawl",
        "model references",
        "front-end wiring",
        "overlay",
        "overlay access",
        "private data",
        "inventory",
        "import floors",
        "hardcoded paths",
        "taxonomy",
        "timing contract",
    }
)


def _configured_groups() -> frozenset[str]:
    """Review groups from the environment, with this repository's profile as the default."""
    raw = os.environ.get("REVIEW_GROUPS", "")
    return frozenset(part.strip() for part in raw.split(",") if part.strip()) or frozenset({"ai_workspace"})


@dataclass(frozen=True)
class ReviewConfig:
    """Repository roots, generated pages, baselines and the duplicate tool."""

    root: Path
    source_root: Path
    config_root: Path
    tools_root: Path
    tests_root: Path
    test_cases_root: Path
    notes_root: Path
    agents_root: Path
    batch_root: Path
    review_root: Path
    registries_root: Path
    benchmark_root: Path
    probe_root: Path
    suite_root: Path
    test_output_root: Path
    benchmark_output_root: Path
    state_root: Path
    generated_root: Path
    logs_root: Path
    review_logs_root: Path
    generated_tests_page: Path
    generated_checks_page: Path
    generated_reporters_page: Path
    generated_complexity_page: Path
    semicolon_baseline: Path
    file_length_baseline: Path
    import_floors_baseline: Path
    jscpd_tool: Path
    jscpd_output_root: Path
    typescript_tool: Path
    typescript_config: Path
    corpus_file: Path
    groups: frozenset[str]
    case_writer: str
    benchmark_writer: str
    suite_runners: frozenset[str]

    @classmethod
    def for_root(
        cls,
        root: Path,
        *,
        state_root: Path | None = None,
        logs_root: Path | None = None,
        groups: frozenset[str] | None = None,
        case_writer: str = "CasePaths",
        benchmark_writer: str = "BenchmarkPaths",
        suite_runners: frozenset[str] | None = None,
    ) -> "ReviewConfig":
        """The conventional repository layout under one root, with state, log and profile overrides."""
        root = root.resolve()
        groups = frozenset({"generic"}) if groups is None else groups
        suite_runners = frozenset() if suite_runners is None else suite_runners
        source = root / "scripts"
        config = source / "config"
        data = root / "data"
        tests = source / "tests"
        tools = source / "tools"
        review = source / "review"
        registries = review / "registries"
        state = (state_root or root / project_cfg.RUNS_DIR.name / project_cfg.STATE_DIR.name).resolve()
        logs = (logs_root or state / "logs").resolve()
        generated = state / "generated"
        suffix = ".exe" if sys.platform == "win32" else ""
        framework_tools = project_cfg.BENCHMARK_TOOLS_DIR.relative_to(project_cfg.BASE_DIR)
        return cls(
            root=root,
            source_root=source,
            config_root=config,
            tools_root=tools,
            tests_root=tests,
            test_cases_root=tests / "cases",
            notes_root=root / "notes",
            agents_root=root / ".agents",
            batch_root=root / "bat",
            review_root=review,
            registries_root=registries,
            benchmark_root=source / "benchmarks",
            probe_root=tests / "cases" / "probes",
            suite_root=tests / "cases" / "suites",
            test_output_root=state / "tests",
            benchmark_output_root=data / "benchmarks",
            state_root=state,
            generated_root=generated,
            logs_root=logs,
            review_logs_root=logs / "shared" / "review",
            generated_tests_page=tests / "GENERATED-TESTS.md",
            generated_checks_page=registries / "GENERATED-CHECKS.md",
            generated_reporters_page=registries / "GENERATED-REPORTERS.md",
            generated_complexity_page=registries / "GENERATED-COMPLEXITY-DEBT.md",
            semicolon_baseline=registries / "semicolon-baseline.json",
            file_length_baseline=registries / "file-length-baseline.json",
            import_floors_baseline=registries / "import-floors-baseline.json",
            jscpd_tool=root / framework_tools / "jscpd" / f"jscpd{suffix}",
            jscpd_output_root=generated / "shared" / "jscpd",
            typescript_tool=root / framework_tools / "typescript" / "node_modules" / "typescript" / "lib" / "tsc.js",
            typescript_config=root / "tsconfig.json",
            corpus_file=config / "benchmarks" / "language_corpus.json",
            groups=groups,
            case_writer=case_writer,
            benchmark_writer=benchmark_writer,
            suite_runners=suite_runners,
        )

    @classmethod
    def from_project(cls) -> "ReviewConfig":
        """The current repository's review paths, with its state and log overrides."""
        return replace(
            cls.for_root(
                project_cfg.BASE_DIR,
                state_root=project_cfg.STATE_DIR,
                logs_root=project_cfg.LOGS_DIR,
                groups=_configured_groups(),
            ),
            suite_runners=DEFAULT_SUITE_RUNNERS,
        )

    def section_enabled(self, name: str) -> bool:
        """Whether this profile owns one gate section. AI rules run only in the AI profile."""
        return name not in AI_SECTIONS or "ai_workspace" in self.groups

    def kind_of(self, relative: Path) -> str:
        """The run kind a source-relative path claims: bench, probe, test or other."""
        for kind, root in (
            ("probes", self.probe_root),
            ("tests", self.test_cases_root),
            ("benchmarks", self.benchmark_root),
        ):
            try:
                prefix = root.relative_to(self.source_root)
            except ValueError:
                continue
            if relative.parts[: len(prefix.parts)] == prefix.parts:
                return kind
        return "other"

    def python_sources(self, roots: Iterable[Path]) -> Iterator[tuple[Path, str]]:
        """Every Python source under these roots, as a source-relative path and its text."""
        for root in roots:
            for path in sorted(root.rglob("*.py")):
                if "__pycache__" in path.parts or path.name == "__init__.py":
                    continue
                yield path.relative_to(self.source_root), path.read_text(encoding="utf-8", errors="replace")

    @property
    def test_prefix(self) -> str:
        """Repo-relative test directory with its trailing slash."""
        return self.tests_root.relative_to(self.root).as_posix() + "/"

    def relative(self, path: Path) -> str:
        """A path as findings show it: relative inside the tree, absolute outside it."""
        try:
            return path.relative_to(self.root).as_posix()
        except ValueError:
            return path.as_posix()


REVIEW = ReviewConfig.from_project()
