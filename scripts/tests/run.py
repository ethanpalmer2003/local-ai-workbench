"""Run the test classes the change reaches, or every class with `--all`."""

import contextlib
import io
import json
import sys
import unittest
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, overload

from scripts.config import project_config as project_cfg
from scripts.shared import consent
from scripts.shared.file_sets import GitError, NoUpstreamError, changed_since_upstream, staged_since_head
from scripts.shared.platform import terminal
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


@dataclass(frozen=True)
class StampSeams:
    """Optional git and stamp providers for suite-stamp reuse."""

    stamp_path: Callable[[], Path] | None = None
    git_text_or_none: Callable[..., str | None] | None = None
    changed_since_head: Callable[[], list[str]] | None = None
    affected_class_names: Callable[..., set[str]] | None = None


def _stamp_path() -> Path:
    return project_cfg.SHARED_CACHE_DIR / "suite-stamp.json"


def _stamp_file(seams: StampSeams | None = None) -> Path:
    active = StampSeams() if seams is None else seams
    return _stamp_path() if active.stamp_path is None else active.stamp_path()


def _read_stamps(path: Path | None = None) -> list[dict[str, Any]]:
    """Every readable commit-stage suite record, oldest first.

    the earlier single-record format is still
    readable after the move to a history
    """
    try:
        payload = json.loads((_stamp_path() if path is None else path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(payload, dict):
        return []
    records = payload.get("records")
    if isinstance(records, list):
        return [item for item in records if isinstance(item, dict)]
    return [payload] if "tree" in payload else []


def write_suite_stamp(
    classes: Sequence[type[unittest.TestCase]], changed: list[str], *, seams: StampSeams | None = None
) -> None:
    """Record the commit-stage classes that passed, for the push stage to reuse on later commits."""
    from scripts.shared import file_sets

    active = StampSeams() if seams is None else seams
    reader = file_sets.git_text_or_none if active.git_text_or_none is None else active.git_text_or_none
    tree = (reader("write-tree") or "").strip()
    if not tree:
        return
    record: dict[str, Any] = {
        "tree": tree,
        "changed": sorted(set(changed)),
        "classes": sorted(_class_name(item) for item in classes),
    }
    path = _stamp_file(active)
    records = [
        item
        for item in _read_stamps(path)
        if item.get("tree") != tree or sorted(item.get("changed") or []) != record["changed"]
    ]
    records.append(record)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"records": records[-STAMP_LIMIT:]}, indent=1) + "\n", encoding="utf-8")


def _stamp_classes(records: list[dict[str, Any]], tree: str) -> set[str]:
    """The green classes for one commit tree, newest record first."""
    for item in reversed(records):
        if item.get("tree") == tree:
            return {str(name) for name in item.get("classes") or []}
    return set()


def _push_stamps_cover(changed: list[str], *, seams: StampSeams | None = None) -> bool:
    """Whether every unpushed commit has a green stamp covering its own changed path set."""
    from scripts.shared import file_sets

    active = StampSeams() if seams is None else seams
    reader = file_sets.git_text_or_none if active.git_text_or_none is None else active.git_text_or_none
    status = file_sets.changed_since_head if active.changed_since_head is None else active.changed_since_head
    try:
        if status():
            return False
        commits = file_sets.unpushed_commits(read_text=reader)
    except file_sets.GitError:
        return False
    if not commits:
        return False
    records = _read_stamps(_stamp_file(active))
    covered: set[str] = set()
    for sha in commits:
        tree = file_sets.commit_tree(sha, read_text=reader)
        paths = file_sets.commit_paths(sha, read_text=reader)
        if not tree or not paths:
            return False
        record = next((item for item in reversed(records) if item.get("tree") == tree), None)
        if record is None or sorted(record.get("changed") or []) != sorted(paths):
            return False
        covered.update(paths)
    return sorted(covered) == sorted(changed)


def committed_classes(
    changed: list[str], test_classes: Sequence[type[unittest.TestCase]] = (), *, seams: StampSeams | None = None
) -> set[str]:
    """Classes green at earlier unpushed commits that later commits did not invalidate."""
    from scripts.shared import file_sets

    active = StampSeams() if seams is None else seams
    reader = file_sets.git_text_or_none if active.git_text_or_none is None else active.git_text_or_none
    status = file_sets.changed_since_head if active.changed_since_head is None else active.changed_since_head
    try:
        if status():
            return set()
    except file_sets.GitError:
        return set()
    records = _read_stamps(_stamp_file(active))
    commits = file_sets.unpushed_commits(read_text=reader)
    if not commits:
        tree = (reader("rev-parse", "HEAD^{tree}") or "").strip()
        return _stamp_classes(records, tree) if tree else set()
    per_commit = [file_sets.commit_paths(sha, read_text=reader) for sha in commits]
    reused: set[str] = set()
    for index, sha in enumerate(commits):
        classes = _stamp_classes(records, file_sets.commit_tree(sha, read_text=reader))
        if not classes:
            continue
        later = [path for paths in per_commit[index + 1 :] for path in paths]
        if later:
            if not test_classes:
                continue
            from scripts.tests.scoped_selection import affected_class_names

            affected = affected_class_names if active.affected_class_names is None else active.affected_class_names
            classes -= affected(list(test_classes), later)
        reused |= classes
    return reused


if __name__ == "__main__":
    code = terminal.reexec_in_visible_console("scripts.tests.run", sys.argv[1:], "Model-free test suite")
    if code is not None:
        raise SystemExit(code)
    sys.argv = [sys.argv[0], *[argument for argument in sys.argv[1:] if argument != terminal.FLAG]]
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
    explicit = next(
        (flag for flag in ("--staged", "--uncommitted", "--unpushed", "--full") if flag in sys.argv[1:]), None
    )
    mode = explicit[2:] if explicit else ("staged" if committing else "unpushed" if pushing else None)
    strip = {"--push", "--commit", "--staged", "--uncommitted", "--unpushed", "--full"}
    sys.argv = [sys.argv[0], *[argument for argument in sys.argv[1:] if argument not in strip]]
    arguments = sys.argv[1:]
    with timed("default regressions"):
        due_run = False
        upstream_changed: list[str] = []
        automatic_push = pushing and explicit is None and "--all" not in arguments
        if automatic_push:
            due_run = push_schedule.hook_due("full model-free suite")
        if not due_run:
            try:
                upstream_changed = changed_since_upstream()
                if automatic_push and _push_stamps_cover(upstream_changed):
                    print("[SUITE] commit stamps cover this push; nothing to rerun", flush=True)
                    raise SystemExit(0)
                from scripts.shared.code_changes import _python_code_changed

                python_changed = _python_code_changed(upstream_changed)
            except (GitError, NoUpstreamError):
                upstream_changed = []
                python_changed = True
            if pushing and not python_changed:
                print("[PUSH] no Python code change since upstream; the suite is unchanged", flush=True)
                raise SystemExit(0)
        from scripts.tests.scoped_selection import select_test_classes

        stamp_changed: list[str] = []
        try:
            if committing and mode == "staged":
                stamp_changed = staged_since_head()
            selection = select_test_classes(
                _Roster(), full=due_run or "--all" in arguments, mode="full" if due_run else mode
            )
        except GitError as error:
            print(f"[FAIL] git could not report the change: {error}", flush=True)
            raise SystemExit(1) from None
        if not selection.kept:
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
        if total and len(kept) == total and not due_run and not committing:
            from scripts.config.shared import stage_times

            if not consent.ask(
                "Full model-free suite (all test classes)",
                stage_times.high("suite"),
                consent._environment_given(),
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
            push_schedule._complete_full_run()
            print("[PUSH] full suite complete; next at push 20 or 24h", flush=True)
        if status == 0 and committing and mode == "staged":
            write_suite_stamp(kept, stamp_changed)
        raise SystemExit(status)
