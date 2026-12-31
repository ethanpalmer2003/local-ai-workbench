"""One path and policy object for the review checks that do not depend on a component.

The default layout is the repository convention: `scripts/`, `scripts/tests/`, `notes/`, `.agents/`,
`bat/` and the workspace state directory. A repository that uses another layout builds the object once
and passes it on. Component-specific checks keep their own profile until the optional profile split lands.
"""

import os
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.platform import api as platform_api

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
        "platform boundaries",
        "single-owner tokens",
        "option sprawl",
        "visibility",
        "model references",
        "model sync",
        "front-end wiring",
        "overlay",
        "overlay access",
        "private data",
        "inventory",
        "import floors",
        "hardcoded paths",
        "taxonomy",
        "cohesion",
        "one way",
        "timing contract",
        "general specific",
        "specific regressions",
        "model lookups",
        "test coupling",
        "test duplicates",
        "uncited numbers",
        "message durability",
        "version pins",
    }
)


def _configured_groups() -> frozenset[str]:
    """Review groups from the environment, with this repository's profile as the default."""
    raw = os.environ.get("REVIEW_GROUPS", "")
    return frozenset(part.strip() for part in raw.split(",") if part.strip()) or frozenset({"ai_workspace"})


def _layout(root: Path, path: Path) -> Path:
    """Place one project_config path under a checkout root, rebasing shared data into a copy."""
    if root == project_cfg.BASE_DIR:
        return path
    for base, target in ((project_cfg.DATA_DIR, root / "data"), (project_cfg.BASE_DIR, root)):
        if path.is_relative_to(base):
            return target / path.relative_to(base)
    return path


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
        state_root: Path | None = None,
        generated_root: Path | None = None,
        logs_root: Path | None = None,
        groups: frozenset[str] | None = None,
        case_writer: str = "CasePaths",
        benchmark_writer: str = "BenchmarkPaths",
        suite_runners: frozenset[str] | None = None,
    ) -> "ReviewConfig":
        """The conventional repository layout under one root, with state, log and profile overrides."""
        root = root.resolve()
        state = (state_root or _layout(root, project_cfg.STATE_DIR)).resolve()
        generated = (generated_root or _layout(root, project_cfg.GENERATED_DIR)).resolve()
        logs = (logs_root or _layout(root, project_cfg.LOGS_DIR)).resolve()
        suffix = platform_api.EXECUTABLE_SUFFIX
        return cls(
            root=root,
            source_root=_layout(root, project_cfg.SCRIPTS_DIR),
            config_root=_layout(root, project_cfg.CONFIG_DIR),
            tools_root=_layout(root, project_cfg.TOOLS_DIR),
            tests_root=_layout(root, project_cfg.TESTS_DIR),
            test_cases_root=_layout(root, project_cfg.TEST_CASES_DIR),
            notes_root=_layout(root, project_cfg.NOTES_DIR),
            agents_root=_layout(root, project_cfg.AGENTS_DIR),
            batch_root=_layout(root, project_cfg.BAT_DIR),
            review_root=_layout(root, project_cfg.REVIEW_DIR),
            registries_root=_layout(root, project_cfg.REGISTRIES_DIR),
            benchmark_root=_layout(root, project_cfg.SCRIPTS_DIR / "benchmarks"),
            probe_root=_layout(root, project_cfg.TEST_CASES_DIR / "probes"),
            suite_root=_layout(root, project_cfg.TEST_CASES_DIR / "suites"),
            test_output_root=_layout(root, project_cfg.TEST_OUTPUT_DIR),
            benchmark_output_root=_layout(root, project_cfg.BENCHMARK_OUTPUT_DIR),
            state_root=state,
            generated_root=generated,
            logs_root=logs,
            review_logs_root=logs / "shared" / "review",
            generated_tests_page=_layout(root, project_cfg.GENERATED_TESTS_PAGE),
            generated_checks_page=_layout(root, project_cfg.GENERATED_CHECKS_PAGE),
            generated_reporters_page=_layout(root, project_cfg.GENERATED_REPORTERS_PAGE),
            generated_complexity_page=_layout(root, project_cfg.GENERATED_COMPLEXITY_DEBT_PAGE),
            import_floors_baseline=_layout(root, project_cfg.IMPORT_FLOORS_BASELINE),
            jscpd_tool=_layout(root, project_cfg.BENCHMARK_TOOLS_DIR) / "jscpd" / f"jscpd{suffix}",
            jscpd_output_root=generated / "shared" / "jscpd",
            typescript_tool=_layout(root, project_cfg.BENCHMARK_TOOLS_DIR)
            / "typescript/node_modules/typescript/lib/tsc.js",
            typescript_config=root / "tsconfig.json",
            corpus_file=_layout(root, project_cfg.component("benchmarks").config_dir) / "language_corpus.json",
            groups=frozenset({"generic"}) if groups is None else groups,
            case_writer=case_writer,
            benchmark_writer=benchmark_writer,
            suite_runners=frozenset() if suite_runners is None else suite_runners,
        )

    @classmethod
    def from_project(cls) -> "ReviewConfig":
        """The current repository's review paths, with its state and log overrides."""
        return cls.for_root(
            project_cfg.BASE_DIR,
            state_root=project_cfg.STATE_DIR,
            generated_root=project_cfg.GENERATED_DIR,
            logs_root=project_cfg.LOGS_DIR,
            groups=_configured_groups(),
            suite_runners=DEFAULT_SUITE_RUNNERS,
        )

    def section_enabled(self, name: str) -> bool:
        """Whether this profile covers one gate section. AI rules run only in the AI profile."""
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
