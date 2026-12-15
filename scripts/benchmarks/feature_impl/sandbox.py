"""Feature-implementation view of the shared exercise workspace: a feature removed, in two modes."""

from pathlib import Path

from scripts.benchmarks.exercise.sandbox import (
    EXERCISE_HIDDEN_FILES,
    EXERCISE_HIDDEN_PREFIXES,
    Workspace,
    apply_edits,
    prepare_workspace,
)
from scripts.benchmarks.feature_impl.cases import MODES, FeatureCase
from scripts.config import project_config as project_cfg


def _apply_removal(root: Path, case: FeatureCase, mode: str) -> None:
    """Remove the feature's code, and its tests too when the mode takes them out."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; choices: {', '.join(MODES)}")
    edits = [(case.code_path, case.code_old, "")]
    if mode == "tests-removed":
        edits.append((case.test_path, case.test_old, ""))
    apply_edits(root, tuple(edits))


def _prompt(root: Path, case: FeatureCase, mode: str, error: str) -> str:
    if mode == "code-only":
        task = (
            "A feature has been removed from this checkout. Its tests remain and now fail. "
            "Reimplement the feature so the tests pass, in the spirit of the surrounding code.\n\n"
            f"Observed failure:\n{error}\n"
        )
    else:
        task = (
            "A feature has been removed from this checkout, with its tests. "
            "Reimplement it from the specification below; the surrounding callers show how it is used.\n\n"
            f"{case.spec}\n"
        )
    return (
        f"You are in a disposable copy of a repository at {root}.\n\n"
        f"{task}\n"
        "Rules:\n"
        f"- Work only inside {root}. Do not read or write outside it.\n"
        "- Git metadata is absent. Do not use git, network access, package installs, or background services.\n"
        "- No approval is possible or needed; proceed without asking.\n"
        "- Read the repository docs, tests and callers. Use `python` from the environment.\n"
        "- When the feature is implemented, reply Done and stop.\n"
    )


def prepare_feature(case: FeatureCase, mode: str, *, require_clean: bool = True) -> Workspace:
    """Copy, remove the feature, prove the probe fails, and refuse a leaking copy."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; choices: {', '.join(MODES)}")
    needles = [case.code_old, str(project_cfg.BASE_DIR), "scripts/benchmarks/feature_impl/cases.py"]
    if mode == "tests-removed":
        needles.append(case.check)
    workspace = prepare_workspace(
        name=f"{case.name}-{mode}",
        edits=lambda root: _apply_removal(root, case, mode),
        probe=case.check,
        needles=needles,
        prompt_text="",
        hidden_prefixes=EXERCISE_HIDDEN_PREFIXES,
        hidden_files=EXERCISE_HIDDEN_FILES,
        require_clean=require_clean,
    )
    workspace.prompt_text = _prompt(workspace.root, case, mode, workspace.error)
    return workspace
