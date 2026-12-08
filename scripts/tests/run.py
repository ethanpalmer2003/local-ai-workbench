"""Run the test classes the change reaches, or every class with `--all` and at the push stage."""

import sys
import unittest
from collections.abc import Sequence
from typing import overload

from scripts.shared import consent
from scripts.shared.code_changes import python_code_changed
from scripts.shared.file_sets import GitError, NoUpstreamError, changed_since_upstream, staged_since_head
from scripts.shared.timing import timed


class _Roster(Sequence[type[unittest.TestCase]]):
    """The test classes, imported only when the selection actually needs them.

    A prose-only change exits before the roster is read, so the 250-odd test modules stay unimported.
    """

    @overload
    def __getitem__(self, index: int) -> type[unittest.TestCase]: ...

    @overload
    def __getitem__(self, index: slice) -> Sequence[type[unittest.TestCase]]: ...

    def __getitem__(self, index: int | slice) -> type[unittest.TestCase] | Sequence[type[unittest.TestCase]]:
        from scripts.tests.registry import TEST_CLASSES

        return TEST_CLASSES[index]

    def __len__(self) -> int:
        from scripts.tests.registry import TEST_CLASSES

        return len(TEST_CLASSES)


if __name__ == "__main__":
    if consent.full_run_refused("scripts.tests.run", sys.argv[1:]):
        print(
            "[REFUSE] the suite runs at commit (--commit, pre-commit hook) and at push "
            f"(--push, pre-push hook); {consent.FLAG} is not a bypass for this entry point. Run one "
            "pytest file when iterating.",
            flush=True,
        )
        raise SystemExit(2)
    pushing = "--push" in sys.argv[1:]
    committing = "--commit" in sys.argv[1:]
    # - the suite's own parser must not see the stage flag
    sys.argv = [sys.argv[0], *[argument for argument in sys.argv[1:] if argument not in ("--push", "--commit")]]
    arguments = sys.argv[1:]
    with timed("default regressions"):
        # - --push is the pre-push stage: every class when a code change is unpushed, none when only
        #   comments, docstrings or prose are, through the same filter the commit stage applies
        try:
            python_changed = python_code_changed(changed_since_upstream())
        except (GitError, NoUpstreamError):
            # No baseline is no evidence, so the push stage runs every class rather than none
            python_changed = True
        if pushing and not python_changed:
            print("[PUSH] no Python code change since upstream; the suite is unchanged", flush=True)
            raise SystemExit(0)
        # - the scope follows the change. --all and --push run every class, and run.py keeps it exhaustive
        try:
            # The commit stage judges the index against `HEAD`, which is exactly what it will record.
            change_set = staged_since_head() if committing else None
        except GitError as error:
            print(f"[FAIL] git could not report the change: {error}", flush=True)
            raise SystemExit(1) from None
        from scripts.tests.scoped_selection import select_test_classes

        selection = select_test_classes(
            _Roster(), full="--all" in arguments or "--push" in arguments, change_set=change_set, staged=committing
        )
        if not selection.kept:
            # - a change set with no Python module runs nothing. Pytest with no node ids would collect all
            print(f"[SCOPE] nothing to run: {selection.reason}; pass --all for every class", flush=True)
            raise SystemExit(0)
        kept = tuple(selection.kept)
        total = len(kept) + len(selection.dropped)
        print(f"[SCOPE] {len(kept)} of {total} test classes ({selection.reason})", flush=True)
        from scripts.tests.cases.suites import frameworks_smoke

        raise SystemExit(frameworks_smoke.main(extra_classes=kept, reason=selection.reason))
