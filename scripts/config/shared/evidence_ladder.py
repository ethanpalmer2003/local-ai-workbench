"""Ordered evidence rungs for one inference engine and model stack.

A passing run at a higher rung is the current evidence for its stack and supersedes every lower
passing rung. Superseded records stay in history and name the record that covers them. The 32K
screen and 128K repo context come from `contexts`, so each number has one owner.
"""

from enum import StrEnum

from scripts.config.shared import contexts


class Rung(StrEnum):
    """Evidence strength, from a served request to a whole-repo task."""

    SERVE = "serve"
    SCREEN = "screen-32k"
    CONTEXT = "context-128k"
    CODING = "coding-benchmark"
    TASK = "task"


ORDER = (Rung.SERVE, Rung.SCREEN, Rung.CONTEXT, Rung.CODING, Rung.TASK)
RANK = {rung: position for position, rung in enumerate(ORDER)}
CODING_KINDS = frozenset({"coding_agent"})
TASK_KINDS = frozenset({"bug_hunt", "feature_impl"})


def rung_for(kind: str, context_window: int | None = None) -> Rung:
    """The rung a run kind and its context window establish.

    A whole-repo task outranks every speed or context check. A coding-agent benchmark sits below a
    task and above a context run. Context runs need the repo tier or larger. the rest are screens.
    """
    if kind in TASK_KINDS:
        return Rung.TASK
    if kind in CODING_KINDS:
        return Rung.CODING
    if kind == "serve":
        return Rung.SERVE
    if context_window is not None and context_window >= contexts.REPO_LIGHT:
        return Rung.CONTEXT
    return Rung.SCREEN
