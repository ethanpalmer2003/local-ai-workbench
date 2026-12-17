"""The HRX fix registry: a marker proves a fix is present, a patch proves it is still needed."""

import subprocess
import unittest
from pathlib import Path

from scripts.download.frameworks.llamacpp.hrx import fixes
from scripts.tests.shared.paths import CasePaths


def result(code: int) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(["git"], code, "", "")


class FakeGit:
    def __init__(self, codes: list[int]):
        self.codes = list(codes)
        self.calls: list[tuple[Path, tuple[str, ...]]] = []

    def __call__(self, root: Path, *args: str) -> subprocess.CompletedProcess[str]:
        self.calls.append((root, args))
        return result(self.codes.pop(0))


class FixStateTests(unittest.TestCase):
    def record(self, folder: Path) -> tuple[fixes.Fix, Path]:
        root = folder / "llama.cpp"
        root.mkdir()
        (root / "file.txt").write_text("plain\n", encoding="utf-8")
        patch_file = folder / "one.patch"
        patch_file.write_text("--- a/file.txt\n+++ b/file.txt\n", encoding="utf-8")
        return fixes.Fix("one", "llama.cpp", "file.txt", "fixed", patch_file, "why"), root

    def test_state_reads_the_marker_first_then_the_patch(self):
        with CasePaths(__file__).temporary_directory() as folder:
            record, root = self.record(Path(folder))
            git = FakeGit([0, 0])
            env = fixes.FixEnvironment({"llama.cpp": root}, git)
            self.assertIs(fixes._state(record, env), fixes.FixState.NEEDED)
            fixes._apply(record, env)
            self.assertEqual(git.calls[-1], (root, ("apply", str(record.patch))))
            (root / "file.txt").write_text("fixed\n", encoding="utf-8")
            self.assertIs(fixes._state(record, env), fixes.FixState.APPLIED)

    def test_a_moved_upstream_reports_drifted_instead_of_pretending(self):
        with CasePaths(__file__).temporary_directory() as folder:
            record, root = self.record(Path(folder))
            env = fixes.FixEnvironment({"llama.cpp": root}, FakeGit([1]))
            self.assertIs(fixes._state(record, env), fixes.FixState.DRIFTED)

    def test_a_missing_checkout_is_not_reported_as_drifted(self):
        with CasePaths(__file__).temporary_directory() as folder:
            record, root = self.record(Path(folder))
            env = fixes.FixEnvironment({"llama.cpp": root / "gone"}, FakeGit([]))
            self.assertIs(fixes._state(record, env), fixes.FixState.MISSING)

    def test_ensure_applies_what_it_can_and_counts_what_it_cannot(self):
        with CasePaths(__file__).temporary_directory() as folder:
            record, root = self.record(Path(folder))
            env = fixes.FixEnvironment({"llama.cpp": root}, FakeGit([1]))
            self.assertEqual(fixes.ensure(fix_records=(record,), env=env), 0)

    def test_every_registered_fix_names_an_existing_patch_and_marker(self):
        records = fixes._records()
        self.assertTrue(records)
        for record in records:
            with self.subTest(fix=record.identity):
                self.assertTrue(record.patch.is_file(), str(record.patch))
                self.assertIn(record.repository, fixes._roots())
                self.assertTrue(record.reason)
                self.assertFalse(Path(record.marker_file).is_absolute(), record.marker_file)
