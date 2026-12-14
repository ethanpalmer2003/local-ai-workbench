"""One place that decides whether a run is long enough to need the user's agreement.

A run expected to pass `LONG_RUN_SECONDS` asks the person at the terminal. An agent or a scheduled
job has nobody to answer, so silence is a refusal and `--yes` is only for a run the user asked for.
Shorter runs never ask, because a scoped gate and the suite finish in seconds and asking there only
trains the reader to answer without looking.

Two kinds of entry point stay out of the duration rule. A launcher starts a service the person then
uses, so a prompt would land in a double-clicked window that nobody watches. And a tool that only
reads or reports has nothing to agree to. Destructive tools carry their own `--apply` or `--dry-run`
default instead, which is a better question than a duration, and an irreversible stop uses
`confirm`, which asks every time.

A third rule is about occasion, not duration: the content gate and the suite run at commit and push
through their hooks. Their entry points refuse anything without `--commit` or `--push`, so no
by-hand flag can unlock a full content run. The local gate, the both-gates run and the suite's scoped
modes are the exceptions: they judge this machine or a scoped change, take seconds, and run by hand.
"""

import argparse
import os
import sys
from pathlib import Path

# the repository's approval bound for a single run, in seconds
LONG_RUN_SECONDS = 300
# the one spelling of the flag a caller passes instead of answering the prompt
FLAG = "--yes"
# hooks have no command-line arguments to carry the flag, so an explicit environment value confirms them
CONSENT_ENV = "AI_CONSENT"
# hook stage flags: pre-commit runs with --commit, pre-push with --push. Anything else is by hand
HOOK_STAGES = ("--commit", "--push")
# the gates a person runs by hand at these entry points: the machine gate, both gates together, and
#   the suite's scoped modes, which run seconds and never the whole suite
MANUAL_ENTRIES = {
    "scripts.review": ("--local", "--all"),
    "scripts.tests.run": ("--staged", "--uncommitted", "--unpushed"),
}
# entry points where --yes is deliberately not a bypass yet. Derived from MANUAL_ENTRIES so the
#   two tables cannot drift apart: a hand mode and the --yes block are one decision, stated once
YES_BLOCKED = frozenset(MANUAL_ENTRIES)


def is_long(expected_seconds: float) -> bool:
    """Whether a run of this expected length is one the person should agree to."""
    return expected_seconds >= LONG_RUN_SECONDS


def _minutes(expected_seconds: float) -> str:
    minutes = expected_seconds / 60
    return f"{minutes:.0f} min" if minutes >= 1 else f"{minutes:.1f} min"


def _agree(prompt: str, refusal: str) -> bool:
    """The one prompt: a person types yes, and anything else, including a closed stdin, refuses."""
    if sys.stdin.isatty():
        print(flush=True)
        print(prompt, flush=True)
        print("[WAIT] nothing runs until you type yes and press Enter; anything else stops the run", flush=True)
        # readline, not input: a captured or closed stdin answers nothing, which is a refusal
        if sys.stdin.readline().strip().lower() == "yes":
            print("[OK] confirmed", flush=True)
            return True
    print(refusal, flush=True)
    return False


def environment_given() -> bool:
    """Whether AI_CONSENT confirms an unattended run started without command-line arguments."""
    return os.environ.get(CONSENT_ENV, "").strip().lower() in {"1", "yes", "true"}


def ask(what: str, expected_seconds: float, given: bool = False, *, always: bool = False) -> bool:
    """Whether `what` may start: a short run always may, a long one needs `--yes` or an answer.

    `always=True` asks even for a run under the duration bound, used for a non-default escalation.
    """
    if given:
        return True
    if not always and not is_long(expected_seconds):
        return True
    minutes = _minutes(expected_seconds)
    return _agree(
        f"{what} takes about {minutes}. Type yes to continue:",
        f"[FAIL] {what} takes about {minutes}; pass --yes or set {CONSENT_ENV}=1 when the user asked for it.",
    )


def confirm(what: str, given: bool = False) -> bool:
    """Whether an irreversible action may run: it always asks, because its cost is not time."""
    if given:
        return True
    return _agree(
        f"{what}. Type yes to continue:", f"[FAIL] {what} needs a yes; pass --yes when the user asked for it."
    )


def take(argv: list[str] | None = None) -> tuple[bool, list[str]]:
    """Split `--yes` out of an argument list: whether it was given, and the rest untouched.

    The one place that spells the flag for a caller with no parser, such as a module that forwards
    its raw arguments to another entry point.
    """
    arguments = list(sys.argv[1:] if argv is None else argv)
    return FLAG in arguments, [argument for argument in arguments if argument != FLAG]


def forward(given: bool, arguments: list[str]) -> list[str]:
    """Re-attach `--yes` when handing arguments to a delegate that would otherwise ask again."""
    return [*([FLAG] if given else []), *arguments]


def require(expected_seconds: float, what: str = "") -> None:
    """Ask before a hardcoded entry point starts. `--yes` anywhere in argv already answers.

    `--help` passes through untouched, because printing usage starts no work.
    """
    if "--help" in sys.argv[1:] or "-h" in sys.argv[1:]:
        return
    given, sys.argv[1:] = take()
    if not ask(what or Path(sys.argv[0]).stem, expected_seconds, given):
        raise SystemExit(1)


def flag(parser: argparse.ArgumentParser) -> None:
    """Add the `--yes` that lets an unattended long run or an irreversible action start."""
    parser.add_argument(
        FLAG, action="store_true", help="confirm a run that takes minutes or stops something; otherwise ask"
    )


def full_run_refused(entry: str, argv: list[str]) -> bool:
    """Whether a full gate or suite entry point must refuse.

    A hook stage always passes. `--yes` would confirm a by-hand full run, but an entry point on
    `YES_BLOCKED` ignores it until its name is removed from that list.
    """
    if any(stage in argv for stage in (*HOOK_STAGES, *MANUAL_ENTRIES.get(entry, ()))):
        return False
    return FLAG not in argv or entry in YES_BLOCKED
