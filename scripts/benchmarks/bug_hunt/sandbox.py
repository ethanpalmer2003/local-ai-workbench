"""Bug-hunt view of the shared exercise workspace: one injected defect, reproduced before handover."""

from dataclasses import dataclass
from pathlib import Path

from scripts.benchmarks.bug_hunt.bugs import Bug
from scripts.benchmarks.exercise.sandbox import (
    EXERCISE_HEADER,
    EXERCISE_HIDDEN_FILES,
    EXERCISE_HIDDEN_PREFIXES,
    Workspace,
    benchmark_prompt,
    changed_paths,
    last_error_line,
    prepare_workspace,
    replace_once,
    run_python,
    tree_manifest,
)
from scripts.benchmarks.exercise.sandbox import leak_candidates as _leaks
from scripts.config import project_config as project_cfg

HIDDEN_PREFIXES = EXERCISE_HIDDEN_PREFIXES
HIDDEN_FILES = EXERCISE_HIDDEN_FILES
SANDBOX_HEADER = EXERCISE_HEADER

__all__ = [
    "SANDBOX_HEADER",
    "Sandbox",
    "apply_bug",
    "changed_paths",
    "last_error_line",
    "leak_candidates",
    "prepare_sandbox",
    "replace_once",
    "run_python",
    "tree_manifest",
]


@dataclass
class Sandbox:
    """One prepared workspace and the failure an agent receives."""

    workspace: Workspace
    bug: Bug

    @property
    def home(self) -> Path:
        return self.workspace.home

    @property
    def root(self) -> Path:
        return self.workspace.root

    @property
    def commit(self) -> str:
        return self.workspace.commit

    @property
    def error(self) -> str:
        return self.workspace.error

    @property
    def repro_log(self) -> str:
        return self.workspace.probe_log

    def prompt(self) -> str:
        """The whole task, with the captured failure and the sandbox rules."""
        return self.workspace.prompt()

    def remove(self) -> None:
        """Delete the copy, which is the revert for every change the agent made."""
        self.workspace.remove()


def apply_bug(root: Path, bug: Bug) -> None:
    """Install the defect in the copied checkout."""
    replace_once(root / bug.path, bug.old, bug.new)


def leak_candidates(root: Path, bug: Bug) -> list[str]:
    """Names that must not reach the copy: the fixed source, the harness and the real root."""
    return _leaks(
        root, [bug.old, str(project_cfg.BASE_DIR), project_cfg.repo_relative(project_cfg.BUG_HUNT_CASES_MODULE)]
    )


def _prompt_text(root: Path, error: str) -> str:
    return benchmark_prompt("BUG-HUNT-PROMPT.md", root=str(root), error=error)


def prepare_sandbox(bug: Bug, require_clean: bool = True) -> Sandbox:
    """Copy, inject, reproduce, and refuse to hand over a leaking or non-reproducing copy.

    the prompt names the captured failure, which only the probe in the copy can produce, so its
      text is filled in from the probe result after the workspace is built
    """
    workspace = prepare_workspace(
        name=bug.name,
        edits=lambda root: apply_bug(root, bug),
        probe=bug.repro,
        needles=[bug.old, str(project_cfg.BASE_DIR), project_cfg.repo_relative(project_cfg.BUG_HUNT_CASES_MODULE)],
        prompt_text="",
        hidden_prefixes=HIDDEN_PREFIXES,
        hidden_files=HIDDEN_FILES,
        require_clean=require_clean,
    )
    workspace.prompt_text = _prompt_text(workspace.root, workspace.error)
    return Sandbox(workspace, bug)
