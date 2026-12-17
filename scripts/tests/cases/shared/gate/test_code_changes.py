"""The code-change question: a prose-only Python edit is not a change, a real one is."""

import unittest
from pathlib import Path

from scripts.shared import code_changes
from scripts.shared.code_changes import TextSources
from scripts.tests.shared.paths import CasePaths


class CodeChangeStageTests(unittest.TestCase):
    """The push stage asks the same question the commit stage asks: did any code change."""

    def _tree(self, folder: str, current: str) -> Path:
        root = Path(folder)
        (root / "scripts").mkdir()
        (root / "scripts" / "run.py").write_text(current, encoding="utf-8")
        return root

    def test_a_docstring_only_edit_is_not_a_code_change(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = self._tree(folder, '"""New docstring."""\nVALUE = 1\n')
            sources = TextSources(
                upstream=lambda _paths, _root: {"scripts/run.py": '"""Old docstring."""\nVALUE = 1\n'}
            )
            self.assertEqual(code_changes._paths_with_code_changes(["scripts/run.py"], root, sources=sources), [])

    def test_a_code_edit_is_a_code_change(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = self._tree(folder, '"""New docstring."""\nVALUE = 2\n')
            sources = TextSources(
                upstream=lambda _paths, _root: {"scripts/run.py": '"""Old docstring."""\nVALUE = 1\n'}
            )
            self.assertEqual(
                code_changes._paths_with_code_changes(["scripts/run.py"], root, sources=sources), ["scripts/run.py"]
            )

    def test_a_deleted_python_file_is_a_change_and_a_document_is_not_judged_here(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = self._tree(folder, "VALUE = 1\n")
            sources = TextSources(upstream=lambda _paths, _root: {})
            self.assertEqual(
                code_changes._paths_with_code_changes(["notes/TODO.md", "scripts/removed.py"], root, sources=sources),
                ["scripts/removed.py"],
            )

    def test_a_document_or_batch_only_set_judges_nothing_and_reads_no_upstream_copy(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = self._tree(folder, "VALUE = 1\n")
            calls: list[tuple[list[str], Path | None]] = []

            def upstream(paths: list[str], path_root: Path | None) -> dict[str, str]:
                calls.append((paths, path_root))
                return {}

            sources = TextSources(upstream=upstream)
            self.assertEqual(
                code_changes._paths_with_code_changes(["notes/TODO.md", "bat/checks/a.bat"], root, sources=sources), []
            )
            self.assertEqual(calls, [])

    def test_a_document_or_a_batch_file_does_not_count_for_the_push(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = self._tree(folder, "VALUE = 1\n")
            calls: list[tuple[list[str], Path | None]] = []

            def upstream(paths: list[str], path_root: Path | None) -> dict[str, str]:
                calls.append((paths, path_root))
                return {}

            sources = TextSources(upstream=upstream)
            self.assertFalse(
                code_changes._python_code_changed(["notes/TODO.md", "bat/checks/a.bat"], root, sources=sources)
            )
            self.assertEqual(calls, [])

    def test_a_docstring_only_python_edit_does_not_count_for_the_push(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = self._tree(folder, '"""New docstring."""\nVALUE = 1\n')
            sources = TextSources(
                upstream=lambda _paths, _root: {"scripts/run.py": '"""Old docstring."""\nVALUE = 1\n'}
            )
            self.assertFalse(
                code_changes._python_code_changed(["scripts/run.py", "notes/TODO.md"], root, sources=sources)
            )

    def test_a_python_code_edit_counts_for_the_push(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = self._tree(folder, '"""New docstring."""\nVALUE = 2\n')
            sources = TextSources(
                upstream=lambda _paths, _root: {"scripts/run.py": '"""Old docstring."""\nVALUE = 1\n'}
            )
            self.assertTrue(
                code_changes._python_code_changed(["notes/TODO.md", "scripts/run.py"], root, sources=sources)
            )

    def test_an_unreadable_upstream_copy_counts_as_a_change(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = self._tree(folder, "VALUE = 1\n")

            def upstream(_paths: list[str], _root: Path | None) -> dict[str, str]:
                raise code_changes.GitError("no git")

            sources = TextSources(upstream=upstream)
            self.assertEqual(
                code_changes._paths_with_code_changes(["scripts/run.py"], root, sources=sources), ["scripts/run.py"]
            )

    def test_the_staged_verdict_reads_head_and_the_index_not_the_working_copy(self):
        """the working copy holds a code edit, but the commit records the docstring-only change."""
        with CasePaths(__file__).temporary_directory() as folder:
            root = self._tree(folder, "VALUE = 99\n")
            sources = TextSources(
                head=lambda _paths, _root: {"scripts/run.py": '"""Old."""\nVALUE = 1\n'},
                index=lambda _paths, _root: {"scripts/run.py": '"""New."""\nVALUE = 1\n'},
            )
            self.assertEqual(
                code_changes._paths_with_code_changes(["scripts/run.py"], root, staged=True, sources=sources), []
            )

    def test_a_staged_code_edit_is_a_change_however_the_working_copy_reads(self):
        """the working copy has the old code back, but the index is what will be recorded."""
        with CasePaths(__file__).temporary_directory() as folder:
            root = self._tree(folder, "VALUE = 1\n")
            sources = TextSources(
                head=lambda _paths, _root: {"scripts/run.py": "VALUE = 1\n"},
                index=lambda _paths, _root: {"scripts/run.py": "VALUE = 2\n"},
            )
            self.assertEqual(
                code_changes._paths_with_code_changes(["scripts/run.py"], root, staged=True, sources=sources),
                ["scripts/run.py"],
            )

    def test_a_staged_deletion_is_a_change_even_with_the_file_on_disk(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = self._tree(folder, "VALUE = 1\n")
            sources = TextSources(
                head=lambda _paths, _root: {"scripts/run.py": "VALUE = 1\n"}, index=lambda _paths, _root: {}
            )
            self.assertEqual(
                code_changes._paths_with_code_changes(["scripts/run.py"], root, staged=True, sources=sources),
                ["scripts/run.py"],
            )

    def test_a_git_failure_at_commit_reads_every_path_as_a_change(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = self._tree(folder, "VALUE = 1\n")

            def head(_paths: list[str], _root: Path | None) -> dict[str, str]:
                raise code_changes.GitError("no git")

            sources = TextSources(head=head)
            self.assertEqual(
                code_changes._paths_with_code_changes(["scripts/run.py"], root, staged=True, sources=sources),
                ["scripts/run.py"],
            )


if __name__ == "__main__":
    unittest.main()
