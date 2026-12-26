"""Suite stamp reuse rules for the scoped test runner."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.tests.shared.git_fixtures import git_answer
from scripts.tests.shared.paths import CasePaths


class SuiteStampTests(unittest.TestCase):
    class One(unittest.TestCase):
        pass

    class Two(unittest.TestCase):
        pass

    @staticmethod
    def _name(test_class: type[unittest.TestCase]) -> str:
        return f"{test_class.__module__}.{test_class.__qualname__}"

    def _stamp(self, stamp: Path, tree: str, classes: list[type[unittest.TestCase]], changed: list[str]) -> None:
        from scripts.tests import run

        seams = run.StampSeams(stamp_path=lambda: stamp, git_text_or_none=lambda *_args, **_kwargs: tree)
        run.write_suite_stamp(classes, changed, seams=seams)

    def _run(
        self,
        stamp: Path,
        commits: list[tuple[str, str, list[str]]],
        changed: list[str],
        uncommitted: list[str] | None = None,
        classes: tuple[type[unittest.TestCase], ...] = (),
        head_tree: str = "",
        invalidated: set[str] | None = None,
    ):
        from scripts.tests import run

        affected_calls: list[tuple[list[type[unittest.TestCase]], list[str]]] = []

        def affected(test_classes: list[type[unittest.TestCase]], later: list[str]) -> set[str]:
            affected_calls.append((test_classes, later))
            return set(invalidated or ())

        seams = run.StampSeams(
            stamp_path=lambda: stamp,
            git_text_or_none=git_answer(commits, head_tree),
            changed_since_head=lambda: list(uncommitted or []),
            affected_class_names=affected,
        )
        reused = run.committed_classes(changed, classes, seams=seams)
        return reused, affected_calls

    def test_a_green_commit_stamp_is_reused_for_the_same_tree_and_paths(self):
        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            self._stamp(stamp, "abc", [self.One], ["notes/TODO.md"])
            reused, _affected = self._run(
                stamp, [("c1", "abc", ["notes/TODO.md"])], ["notes/TODO.md"], classes=(self.One,)
            )
        self.assertEqual(reused, {self._name(self.One)})

    def test_the_push_fast_path_requires_green_stamps_for_every_commit(self):
        from scripts.tests import run

        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            self._stamp(stamp, "abc", [self.One], ["scripts/a.py"])
            commits = [("c1", "abc", ["scripts/a.py"])]
            seams = run.StampSeams(
                stamp_path=lambda: stamp, git_text_or_none=git_answer(commits, "abc"), changed_since_head=lambda: []
            )
            self.assertTrue(run._push_stamps_cover(["scripts/a.py"], seams=seams))
            self.assertFalse(run._push_stamps_cover(["scripts/b.py"], seams=seams))
            dirty = run.StampSeams(
                stamp_path=lambda: stamp,
                git_text_or_none=git_answer(commits, "abc"),
                changed_since_head=lambda: ["notes/OTHER.md"],
            )
            self.assertFalse(run._push_stamps_cover(["scripts/a.py"], seams=dirty))
            self._stamp(stamp, "t2", [self.Two], ["scripts/b.py"])
            multiple = run.StampSeams(
                stamp_path=lambda: stamp,
                git_text_or_none=git_answer([("c1", "abc", ["scripts/a.py"]), ("c2", "t2", ["scripts/b.py"])], "t2"),
                changed_since_head=lambda: [],
            )
            self.assertTrue(run._push_stamps_cover(["scripts/a.py", "scripts/b.py"], seams=multiple))
            self.assertFalse(run._push_stamps_cover(["scripts/a.py"], seams=multiple))
            missing = run.StampSeams(
                stamp_path=lambda: stamp,
                git_text_or_none=git_answer(
                    [("c1", "abc", ["scripts/a.py"]), ("c2", "t2", ["scripts/b.py"]), ("c3", "t3", ["scripts/c.py"])],
                    "t3",
                ),
                changed_since_head=lambda: [],
            )
            self.assertFalse(run._push_stamps_cover(["scripts/a.py", "scripts/b.py", "scripts/c.py"], seams=missing))

    def test_a_different_tree_or_uncommitted_edit_is_not_reused(self):
        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            self._stamp(stamp, "abc", [self.One, self.Two], ["notes/TODO.md"])
            self.assertEqual(self._run(stamp, [("c1", "def", ["notes/TODO.md"])], ["notes/TODO.md"])[0], set())
            self.assertEqual(
                self._run(stamp, [("c1", "abc", ["notes/TODO.md"])], ["notes/TODO.md"], ["notes/OTHER.md"])[0], set()
            )

    def test_the_same_tree_reuses_after_an_amend_path_change(self):
        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            self._stamp(stamp, "abc", [self.One, self.Two], ["notes/OTHER.md"])
            reused, _affected = self._run(
                stamp, [("c1", "abc", ["notes/TODO.md"])], ["notes/TODO.md"], classes=(self.One, self.Two)
            )
        self.assertEqual(reused, {self._name(self.One), self._name(self.Two)})

    def test_two_unpushed_commits_compose_and_later_paths_invalidate(self):
        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            self._stamp(stamp, "t1", [self.One], ["notes/a.md"])
            self._stamp(stamp, "t2", [self.Two], ["notes/b.md"])
            commits = [("c1", "t1", ["notes/a.md"]), ("c2", "t2", ["notes/b.md"])]
            reused, affected = self._run(
                stamp,
                commits,
                ["notes/a.md", "notes/b.md"],
                classes=(self.One, self.Two),
                invalidated={self._name(self.One)},
            )
        self.assertEqual(reused, {self._name(self.Two)})
        self.assertEqual(affected, [([self.One, self.Two], ["notes/b.md"])])

    def test_a_commit_without_a_record_invalidates_the_earlier_stamps(self):
        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            self._stamp(stamp, "t1", [self.One], ["scripts/a.py"])
            commits = [("c1", "t1", ["scripts/a.py"]), ("c2", "t2", ["scripts/b.py"])]
            reused, _affected = self._run(
                stamp,
                commits,
                ["scripts/a.py", "scripts/b.py"],
                classes=(self.One, self.Two),
                invalidated={self._name(self.One)},
            )
        self.assertEqual(reused, set())

    def test_without_an_upstream_range_the_exact_match_still_applies(self):
        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            self._stamp(stamp, "abc", [self.One], ["notes/TODO.md"])
            reused, _affected = self._run(stamp, [], ["notes/TODO.md"], classes=(self.One,), head_tree="abc")
        self.assertEqual(reused, {self._name(self.One)})

    def test_the_legacy_single_record_file_is_read(self):
        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            stamp.write_text(
                '{"tree": "abc", "changed": ["notes/TODO.md"], "classes": ["' + self._name(self.One) + '"]}\n',
                encoding="utf-8",
            )
            reused, _affected = self._run(stamp, [("c1", "abc", ["notes/TODO.md"])], ["notes/TODO.md"])
        self.assertEqual(reused, {self._name(self.One)})

    def test_suite_runner_gets_only_forwarded_arguments(self):
        from scripts.tests import run

        seen: list[list[str]] = []
        original = list(sys.argv)

        def fake_main(*, extra_classes, reason):
            seen.append(list(sys.argv))
            return 0

        with patch("scripts.tests.cases.suites.frameworks_smoke.main", fake_main):
            invocation = run._invocation(["--commit", "--all"])
            self.assertEqual(run._run_classes(invocation, (), "reason"), 0)
        self.assertEqual(seen, [[original[0], "--all"]])
        self.assertEqual(sys.argv, original)


if __name__ == "__main__":
    unittest.main()
