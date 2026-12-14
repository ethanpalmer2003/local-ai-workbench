"""Run the test classes the change reaches, or every class with `--all`."""

import contextlib
import io
import json
import sys
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any, overload

from scripts.config import project_config as project_cfg
from scripts.shared import consent
from scripts.shared.code_changes import python_code_changed
from scripts.shared.file_sets import GitError, NoUpstreamError, changed_since_upstream, staged_since_head
from scripts.shared.timing import timed
from scripts.tools import push_schedule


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


STAMP_LIMIT = 100


def _stamp_path() -> Path:
    return project_cfg.SHARED_CACHE_DIR / "suite-stamp.json"


def _read_stamps() -> list[dict[str, Any]]:
    """Every readable commit-stage suite record, oldest first."""
    try:
        payload = json.loads(_stamp_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(payload, dict):
        return []
    records = payload.get("records")
    if isinstance(records, list):
        return [item for item in records if isinstance(item, dict)]
    # the earlier single-record format is still readable after the move to a history
    return [payload] if "tree" in payload else []


def write_suite_stamp(classes: Sequence[type[unittest.TestCase]], changed: list[str]) -> None:
    """Record the commit-stage classes that passed, for the push stage to reuse on later commits."""
    from scripts.shared import file_sets

    tree = (file_sets.git_text_or_none("write-tree") or "").strip()
    if not tree:
        return
    record: dict[str, Any] = {
        "tree": tree,
        "changed": sorted(set(changed)),
        "classes": sorted(_class_name(item) for item in classes),
    }
    records = [
        item
        for item in _read_stamps()
        if item.get("tree") != tree or sorted(item.get("changed") or []) != record["changed"]
    ]
    records.append(record)
    path = _stamp_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"records": records[-STAMP_LIMIT:]}, indent=1) + "\n", encoding="utf-8")


def _stamp_classes(records: list[dict[str, Any]], tree: str) -> set[str]:
    """The green classes for one commit tree, newest record first."""
    for item in reversed(records):
        if item.get("tree") == tree:
            return {str(name) for name in item.get("classes") or []}
    return set()


def committed_classes(changed: list[str], test_classes: Sequence[type[unittest.TestCase]] = ()) -> set[str]:
    """Classes green at earlier unpushed commits that later commits did not invalidate."""
    from scripts.shared import file_sets

    try:
        if file_sets.changed_since_head():
            return set()
    except file_sets.GitError:
        return set()
    records = _read_stamps()
    commits = file_sets.unpushed_commits()
    if not commits:
        tree = (file_sets.git_text_or_none("rev-parse", "HEAD^{tree}") or "").strip()
        return _stamp_classes(records, tree) if tree else set()
    per_commit = [file_sets.commit_paths(sha) for sha in commits]
    reused: set[str] = set()
    for index, sha in enumerate(commits):
        classes = _stamp_classes(records, file_sets.commit_tree(sha))
        if not classes:
            continue
        later = [path for paths in per_commit[index + 1 :] for path in paths]
        if later:
            if not test_classes:
                continue
            from scripts.tests.scoped_selection import affected_class_names

            classes -= affected_class_names(list(test_classes), later)
        reused |= classes
    return reused


if __name__ == "__main__":
    if consent.full_run_refused("scripts.tests.run", sys.argv[1:]):
        print(
            "[REFUSE] the suite runs at commit (--commit, pre-commit hook) and at push "
            f"(--push, pre-push hook); {consent.FLAG} is not a bypass for this entry point. Run one "
            "pytest file when iterating, or a scoped mode (--staged, --uncommitted, --unpushed) by hand.",
            flush=True,
        )
        raise SystemExit(2)
    pushing = "--push" in sys.argv[1:]
    committing = "--commit" in sys.argv[1:]
    # an explicit mode flag wins over the hook stage mapping. --all keeps its whole-suite meaning
    explicit = next(
        (flag for flag in ("--staged", "--uncommitted", "--unpushed", "--full") if flag in sys.argv[1:]), None
    )
    mode = explicit[2:] if explicit else ("staged" if committing else "unpushed" if pushing else None)
    # the suite's own parser must not see the stage or mode flags
    strip = {"--push", "--commit", "--staged", "--uncommitted", "--unpushed", "--full"}
    sys.argv = [sys.argv[0], *[argument for argument in sys.argv[1:] if argument not in strip]]
    arguments = sys.argv[1:]
    with timed("default regressions"):
        due_run = False
        if pushing and explicit is None and "--all" not in arguments:
            if not push_schedule.hook_due("full model-free suite"):
                raise SystemExit(0)
            due_run = True
        else:
            # --push is the pre-push stage: the classes the unpushed change reaches, none when only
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
        # the scope follows the mode. The commit hook maps to staged, push to the unpushed range, and a
        #   manifest change or deletion still runs every class inside the selector
        from scripts.tests.scoped_selection import select_test_classes

        stamp_changed: list[str] = []
        try:
            # the stamp records the staged set the commit run judged, captured before anything runs
            if committing and mode == "staged":
                stamp_changed = staged_since_head()
            selection = select_test_classes(
                _Roster(), full=due_run or "--all" in arguments, mode="full" if due_run else mode
            )
        except GitError as error:
            print(f"[FAIL] git could not report the change: {error}", flush=True)
            raise SystemExit(1) from None
        if not selection.kept:
            # a change set with no Python module runs nothing. Pytest with no node ids would collect all
            print(f"[SCOPE] nothing to run: {selection.reason}; pass --all for every class", flush=True)
            raise SystemExit(0)
        kept = tuple(selection.kept)
        total = len(kept) + len(selection.dropped)
        if pushing and not due_run:
            reused = committed_classes(upstream_changed, kept)
            if reused:
                before = len(kept)
                kept = tuple(item for item in kept if _class_name(item) not in reused)
                print(f"[SUITE] reusing {before - len(kept)} class(es) green at commit", flush=True)
                if not kept:
                    print("[SUITE] every class was green at commit; nothing to rerun", flush=True)
                    raise SystemExit(0)
        # commit and due pre-push runs are normal operations. Only an explicit full run asks
        if total and len(kept) == total and not due_run and not committing:
            from scripts.config.shared import stage_times

            if not consent.ask(
                "Full model-free suite (all test classes)",
                stage_times.high("suite"),
                consent.environment_given(),
                always=True,
            ):
                print(
                    f"[NEXT] full suite needs consent: answer yes at the prompt or set {consent.CONSENT_ENV}=1",
                    flush=True,
                )
                raise SystemExit(1)
        print(f"[SCOPE] {len(kept)} of {total} test classes ({selection.reason})", flush=True)
        from scripts.tests.cases.suites import frameworks_smoke

        buffer = io.StringIO()
        errors = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(errors):
            status = frameworks_smoke.main(extra_classes=kept, reason=selection.reason)
        if status == 0:
            for line in buffer.getvalue().splitlines():
                if line.startswith("[SUITE]"):
                    print(line, flush=True)
        else:
            print(buffer.getvalue(), end="", flush=True)
            print(errors.getvalue(), end="", flush=True)
        if status == 0 and due_run:
            push_schedule.complete_full_run()
            print("[PUSH] full model-free suite complete: next full run after 20 pushes or 24h", flush=True)
        if status == 0 and committing and mode == "staged":
            write_suite_stamp(kept, stamp_changed)
        raise SystemExit(status)
