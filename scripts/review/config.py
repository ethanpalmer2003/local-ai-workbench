"""One path and policy object for the review checks that do not depend on a component.

The default layout is the repository convention: `scripts/`, `scripts/tests/`, `notes/`, `.agents/`,
`bat/` and `runs/state/`. A repository that uses another layout builds the object once and passes it
on. Component-specific checks keep their own profile until the optional profile split lands.
"""

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg

AI_SECTIONS = frozenset(
    {
        "layout",
        "local state",
        "docs",
        "single-owner tokens",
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
    corpus_file: Path
    groups: frozenset[str]

    @classmethod
    def for_root(
        cls,
        root: Path,
        *,
        state_root: Path | None = None,
        logs_root: Path | None = None,
        groups: frozenset[str] | None = None,
    ) -> "ReviewConfig":
        """The conventional repository layout under one root, with state, log and profile overrides."""
        root = root.resolve()
        groups = frozenset({"generic"}) if groups is None else groups
        source = root / "scripts"
        config = source / "config"
        tests = source / "tests"
        tools = source / "tools"
        review = source / "review"
        registries = review / "registries"
        state = (state_root or root / "runs" / "state").resolve()
        logs = (logs_root or state / "logs").resolve()
        generated = state / "generated"
        suffix = ".exe" if sys.platform == "win32" else ""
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
            jscpd_tool=root / "frameworks" / "benchmarks" / "jscpd" / f"jscpd{suffix}",
            jscpd_output_root=generated / "shared" / "jscpd",
            corpus_file=config / "benchmarks" / "language_corpus.json",
            groups=groups,
        )

    @classmethod
    def from_project(cls) -> "ReviewConfig":
        """The current repository's review paths, with its state and log overrides."""
        return cls.for_root(
            project_cfg.BASE_DIR,
            state_root=project_cfg.STATE_DIR,
            logs_root=project_cfg.LOGS_DIR,
            groups=_configured_groups(),
        )

    def section_enabled(self, name: str) -> bool:
        """Whether this profile owns one gate section. AI rules run only in the AI profile."""
        return name not in AI_SECTIONS or "ai_workspace" in self.groups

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
