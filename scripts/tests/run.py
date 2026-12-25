"""Run the test classes the change reaches, or every class with `--all`."""

import contextlib
import io
import json
import sys
import unittest
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, overload

from scripts.config import project_config as project_cfg
from scripts.shared import consent
from scripts.shared.file_sets import GitError, NoUpstreamError, changed_since_upstream, staged_since_head
from scripts.shared.platform import terminal
from scripts.shared.timing import timed
from scripts.tools import push_schedule


class _Roster(Sequence[Any]):
    """The test references, parsed only when the selection actually needs them.

    A prose-only change exits before the roster is read, and a scoped change imports only the selected
    test modules when it runs them.
    """

    @overload
    def __getitem__(self, index: int) -> Any: ...

    @overload
    def __getitem__(self, index: slice) -> Sequence[Any]: ...

    def __getitem__(self, index: int | slice) -> Any:
        from scripts.tests.registry import test_references

        return test_references()[index]

    def __len__(self) -> int:
        from scripts.tests.registry import test_references

        return len(test_references())

    def __iter__(self) -> Iterator[Any]:
        from scripts.tests.registry import test_references

        return iter(test_references())


def _class_name(test_class: object) -> str:
    from scripts.tests.registry import test_module, test_qualname

    return f"{test_module(test_class)}.{test_qualname(test_class)}"


def _resolve_classes(test_classes: Sequence[object]) -> tuple[type[unittest.TestCase], ...]:
    from scripts.tests.registry import resolve_test_classes

    return resolve_test_classes(test_classes)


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


@dataclass(frozen=True)
class _Invocation:
    """One suite command line split into its stage, scope and forwarded arguments."""

    pushing: bool
    committing: bool
    mode: str | None
    arguments: list[str]
    automatic_push: bool


def _invocation(raw: list[str]) -> _Invocation:
    pushing = "--push" in raw
    committing = "--commit" in raw
    explicit = next((flag for flag in ("--staged", "--uncommitted", "--unpushed", "--full") if flag in raw), None)
    mode = explicit[2:] if explicit else ("staged" if committing else "unpushed" if pushing else None)
    strip = {"--push", "--commit", "--staged", "--uncommitted", "--unpushed", "--full"}
    arguments = [argument for argument in raw if argument not in strip]
    automatic_push = pushing and explicit is None and "--all" not in arguments
    return _Invocation(pushing, committing, mode, arguments, automatic_push)


def _push_guard(invocation: _Invocation, due_run: bool) -> tuple[int | None, list[str]]:
    """Return an early exit status and the upstream change list before selection."""
    if due_run:
        return None, []
    try:
        upstream_changed = changed_since_upstream()
        if invocation.automatic_push and _push_stamps_cover(upstream_changed):
            print("[SUITE] commit stamps cover this push; nothing to rerun", flush=True)
            return 0, []
        from scripts.shared.code_changes import _python_code_changed

        python_changed = _python_code_changed(upstream_changed)
    except (GitError, NoUpstreamError):
        upstream_changed = []
        python_changed = True
    if invocation.pushing and not python_changed:
        print("[PUSH] no Python code change since upstream; the suite is unchanged", flush=True)
        return 0, []
    return None, upstream_changed


def _select_classes(invocation: _Invocation, due_run: bool) -> tuple[Any | None, list[str]]:
    """Return the selected test classes and staged paths, or None when git failed."""
    from scripts.tests.scoped_selection import select_test_classes

    stamp_changed: list[str] = []
    try:
        if invocation.committing and invocation.mode == "staged":
            stamp_changed = staged_since_head()
        selection = select_test_classes(
            _Roster(), full=due_run or "--all" in invocation.arguments, mode="full" if due_run else invocation.mode
        )
    except GitError as error:
        print(f"[FAIL] git could not report the change: {error}", flush=True)
        return None, []
    return selection, stamp_changed


def _filter_reused(
    kept: tuple[type[unittest.TestCase], ...], upstream_changed: list[str]
) -> tuple[type[unittest.TestCase], ...]:
    reused = committed_classes(upstream_changed, kept)
    if not reused:
        return kept
    before = len(kept)
    remaining = tuple(item for item in kept if _class_name(item) not in reused)
    print(f"[SUITE] reusing {before - len(remaining)} class(es) green at commit", flush=True)
    return remaining


def _full_suite_allowed(invocation: _Invocation, kept_count: int, total: int, due_run: bool) -> bool:
    if not (total and kept_count == total and not due_run and not invocation.committing):
        return True
    from scripts.config.shared import stage_times

    if consent.ask(
        "Full model-free suite (all test classes)", stage_times.high("suite"), consent._environment_given(), always=True
    ):
        return True
    print(f"[NEXT] full suite needs consent: answer yes at the prompt or set {consent.CONSENT_ENV}=1", flush=True)
    return False


def _run_classes(invocation: _Invocation, kept: tuple[type[unittest.TestCase], ...], reason: str) -> int:
    from scripts.tests.cases.suites import frameworks_smoke

    buffer = io.StringIO()
    errors = io.StringIO()
    saved = sys.argv
    try:
        sys.argv = [saved[0], *invocation.arguments]
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(errors):
            status = frameworks_smoke.main(extra_classes=kept, reason=reason)
    finally:
        sys.argv = saved
    if status == 0 and "--verbose" not in invocation.arguments:
        for line in buffer.getvalue().splitlines():
            if line.startswith("[SUITE]"):
                print(line, flush=True)
    else:
        print(buffer.getvalue(), end="", flush=True)
        print(errors.getvalue(), end="", flush=True)
    return status


def _run_selection(
    invocation: _Invocation, selection: Any, stamp_changed: list[str], upstream_changed: list[str], due_run: bool
) -> int:
    kept = tuple(selection.kept)
    total = len(kept) + len(selection.dropped)
    if invocation.pushing and not due_run:
        kept = _filter_reused(kept, upstream_changed)
        if not kept:
            print("[SUITE] every class was green at commit; nothing to rerun", flush=True)
            return 0
    if not _full_suite_allowed(invocation, len(kept), total, due_run):
        return 1
    print(f"[SCOPE] {len(kept)} of {total} test classes ({selection.reason})", flush=True)
    status = _run_classes(invocation, _resolve_classes(kept), selection.reason)
    if status == 0 and due_run:
        push_schedule._complete_full_run()
        print(f"[PUSH] full suite complete; next at {push_schedule._window_label()}", flush=True)
    if status == 0 and invocation.committing and invocation.mode == "staged":
        write_suite_stamp(kept, stamp_changed)
    return status


def main(argv: list[str] | None = None) -> int:
    """Run the scoped or full model-free suite and return its status."""
    invocation = _invocation(list(sys.argv[1:] if argv is None else argv))
    with timed("default regressions"):
        due_run = push_schedule.hook_due("full model-free suite") if invocation.automatic_push else False
        early, upstream_changed = _push_guard(invocation, due_run)
        if early is not None:
            return early
        selection, stamp_changed = _select_classes(invocation, due_run)
        if selection is None:
            return 1
        if not selection.kept:
            print(f"[SCOPE] nothing to run: {selection.reason}; pass --all for every class", flush=True)
            return 0
        return _run_selection(invocation, selection, stamp_changed, upstream_changed, due_run)


if __name__ == "__main__":
    code = terminal.reexec_in_visible_console("scripts.tests.run", sys.argv[1:], "Model-free test suite")
    if code is not None:
        raise SystemExit(code)
    raw = [argument for argument in sys.argv[1:] if argument != terminal.FLAG]
    if consent.full_run_refused("scripts.tests.run", raw):
        print(
            "[REFUSE] the suite runs through the git hooks: --commit checks the scoped change and --push "
            "checks the scoped range plus the periodic full run when due; "
            f"{consent.FLAG} is not a bypass for this entry point. Run one pytest file when iterating, or a "
            "scoped mode (--staged, --uncommitted, --unpushed) by hand.",
            flush=True,
        )
        raise SystemExit(2)
    raise SystemExit(main(raw))
