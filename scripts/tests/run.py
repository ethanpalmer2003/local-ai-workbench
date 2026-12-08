"""Run the test classes the change reaches, or every class with `--all` and at the push stage."""

import json
import sys
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import overload

from scripts.config import project_config as project_cfg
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


def _class_name(test_class: type[unittest.TestCase]) -> str:
    return f"{test_class.__module__}.{test_class.__qualname__}"


def _stamp_path() -> Path:
    return project_cfg.STATE_DIR / "cache" / "shared" / "suite-stamp.json"


def write_suite_stamp(classes: Sequence[type[unittest.TestCase]], changed: list[str]) -> None:
    """Record the commit-stage classes that passed, for the push stage to skip on the same tree."""
    from scripts.shared import file_sets

    tree = (file_sets.git_text_or_none("write-tree") or "").strip()
    if not tree:
        return
    payload = {"tree": tree, "changed": sorted(set(changed)), "classes": sorted(_class_name(item) for item in classes)}
    path = _stamp_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def committed_classes(changed: list[str]) -> set[str]:
    """The classes a green commit-stage run covered for this exact tree and path set."""
    from scripts.shared import file_sets

    try:
        if file_sets.changed_since_head():
            return set()
    except file_sets.GitError:
        return set()
    tree = (file_sets.git_text_or_none("rev-parse", "HEAD^{tree}") or "").strip()
    try:
        payload = json.loads(_stamp_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    if payload.get("tree") != tree or sorted(payload.get("changed") or []) != sorted(set(changed)):
        return set()
    return {str(name) for name in payload.get("classes") or []}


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
            upstream_changed = changed_since_upstream()
            python_changed = python_code_changed(upstream_changed)
        except (GitError, NoUpstreamError):
            # No baseline is no evidence, so the push stage runs every class rather than none
            upstream_changed = []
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
        if pushing:
            reused = committed_classes(upstream_changed)
            if reused:
                before = len(kept)
                kept = tuple(item for item in kept if _class_name(item) not in reused)
                print(f"[SUITE] reusing {before - len(kept)} class(es) green at commit", flush=True)
                if not kept:
                    print("[SUITE] every class was green at commit; nothing to rerun", flush=True)
                    raise SystemExit(0)
        print(f"[SCOPE] {len(kept)} of {total} test classes ({selection.reason})", flush=True)
        from scripts.tests.cases.suites import frameworks_smoke

        status = frameworks_smoke.main(extra_classes=kept, reason=selection.reason)
        if status == 0 and committing:
            write_suite_stamp(kept, change_set or [])
        raise SystemExit(status)
