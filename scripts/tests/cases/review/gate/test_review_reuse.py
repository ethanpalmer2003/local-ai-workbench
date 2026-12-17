"""Commit-stage gate records: reuse per tree and composition across unpushed commits."""

import json
import tempfile
import unittest
from pathlib import Path

CommitSpec = tuple[str, str, list[str]]


class CommitReuseTests(unittest.TestCase):
    def _log(self, folder: Path, name: str = "1.json", **fields: object) -> None:
        row: dict[str, object] = {
            "stage": "commit",
            "tree": "abc",
            "changed": ["notes/TODO.md"],
            "sections": [{"section": "layout", "status": 0}, {"section": "docs", "status": 1}],
        }
        row.update(fields)
        (folder / name).write_text(json.dumps(row), encoding="utf-8")

    @staticmethod
    def _git_answer(commits: list[CommitSpec], head_tree: str = ""):
        def answer(*args: str, **_: object) -> str:
            if args[:2] == ("rev-list", "--reverse"):
                return "\n".join(sha for sha, _tree, _paths in commits)
            if args[0] == "rev-parse" and args[1] == "HEAD^{tree}":
                return head_tree or (commits[-1][1] if commits else "")
            if args[0] == "rev-parse" and args[1].endswith("^{tree}"):
                return next((tree for sha, tree, _paths in commits if f"{sha}^{{tree}}" == args[1]), "")
            if args[0] == "rev-parse" and args[1].endswith("^"):
                return "parent"
            if args[0] == "diff":
                return "\n".join(next((paths for sha, _tree, paths in commits if sha == args[-1]), []))
            return ""

        return answer

    def _sections(
        self,
        folder: Path,
        changed: list[str],
        commits: list[CommitSpec],
        uncommitted: tuple[str, ...] = (),
        head_tree: str = "",
    ) -> set[str]:
        from scripts.review.core import reuse

        seams = reuse.ReuseSeams(
            changed_since_head=lambda: list(uncommitted), git_text_or_none=self._git_answer(commits, head_tree)
        )
        return reuse.committed_sections(changed, folder, seams=seams)

    def test_a_green_commit_run_is_reused_for_the_same_tree_and_set(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(folder)
            commits = [("c1", "abc", ["notes/TODO.md"])]
            self.assertEqual(self._sections(folder, ["notes/TODO.md"], commits), {"layout"})

    def test_an_uncommitted_edit_is_not_reused(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(folder)
            commits = [("c1", "abc", ["notes/TODO.md"])]
            self.assertEqual(self._sections(folder, ["notes/TODO.md"], commits, uncommitted=("notes/OTHER.md",)), set())

    def test_a_different_tree_is_not_reused(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(folder, name="1.json", tree="def")
            commits = [("c1", "abc", ["notes/TODO.md"])]
            self.assertEqual(self._sections(folder, ["notes/TODO.md"], commits), set())

    def test_the_same_tree_reuses_after_an_amend_path_change(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(folder, changed=["notes/OTHER.md"])
            commits = [("c1", "abc", ["notes/TODO.md"])]
            self.assertEqual(self._sections(folder, ["notes/TODO.md"], commits), {"layout"})

    def test_two_unpushed_commits_compose_and_later_paths_invalidate(self):
        """the Python commit reaches duplicates and layout, so only spelling survives from the first.

        commit, and local state is never
        carried to push.
        """
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(
                folder,
                name="1.json",
                tree="t1",
                changed=["notes/a.md"],
                sections=[
                    {"section": "spelling", "status": 0},
                    {"section": "duplicates", "status": 0},
                    {"section": "layout", "status": 0},
                ],
            )
            self._log(
                folder,
                name="2.json",
                tree="t2",
                changed=["scripts/b.py"],
                sections=[
                    {"section": "lint", "status": 0},
                    {"section": "layout", "status": 0},
                    {"section": "local state", "status": 0},
                ],
            )
            commits = [("c1", "t1", ["notes/a.md"]), ("c2", "t2", ["scripts/b.py"])]
            self.assertEqual(
                self._sections(folder, ["notes/a.md", "scripts/b.py"], commits), {"spelling", "lint", "layout"}
            )

    def test_a_commit_without_a_record_contributes_nothing_but_still_invalidates(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(
                folder,
                tree="t1",
                changed=["notes/a.md"],
                sections=[{"section": "spelling", "status": 0}, {"section": "layout", "status": 0}],
            )
            commits = [("c1", "t1", ["notes/a.md"]), ("c2", "t2", ["scripts/b.py"])]
            self.assertEqual(self._sections(folder, ["notes/a.md", "scripts/b.py"], commits), {"spelling"})

    def test_without_an_upstream_range_the_exact_match_still_applies(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(folder, sections=[{"section": "layout", "status": 0}, {"section": "local state", "status": 0}])
            self.assertEqual(self._sections(folder, ["notes/TODO.md"], [], head_tree="abc"), {"layout"})

    def test_a_newer_push_record_does_not_shadow_the_commit_record(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(folder, name="1.json")
            self._log(folder, name="2.json", stage="push")
            commits = [("c1", "abc", ["notes/TODO.md"])]
            self.assertEqual(self._sections(folder, ["notes/TODO.md"], commits), {"layout"})
