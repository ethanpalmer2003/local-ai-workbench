"""The checkout sync policy fast-forwards clean trees and keeps local commits linear."""

import contextlib
import io
import subprocess
import unittest
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.tests.shared.model_free import fixture_processes
from scripts.tools.maintenance import sync_repo


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)
    if result.returncode:
        raise AssertionError(result.stderr or result.stdout)
    return result.stdout


def _configure(root: Path) -> None:
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test")


def _commit(root: Path, name: str, text: str) -> None:
    (root / name).write_text(text, encoding="utf-8")
    _git(root, "add", name)
    _git(root, "commit", "-m", f"Add {name}")


def _clones(root: Path) -> tuple[Path, Path, Path]:
    remote = root / "remote.git"
    subprocess.run(["git", "init", "--bare", "--initial-branch=main", str(remote)], capture_output=True, check=True)
    local = root / "local"
    subprocess.run(["git", "clone", str(remote), str(local)], capture_output=True, check=True)
    _configure(local)
    _commit(local, "base.txt", "base\n")
    _git(local, "push", "-u", "origin", "main")
    other = root / "other"
    subprocess.run(["git", "clone", str(remote), str(other)], capture_output=True, check=True)
    _configure(other)
    return remote, local, other


def _run(command: Callable[..., int], root: Path) -> tuple[int, str]:
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        status = command(root=root)
    return status, output.getvalue()


class SyncRepoTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(fixture_processes())

    def test_start_fast_forwards_a_clean_checkout(self):
        with TemporaryDirectory() as folder:
            _remote, local, other = _clones(Path(folder))
            _commit(other, "new.txt", "new\n")
            _git(other, "push")
            status, output = _run(sync_repo._start, local)
            self.assertEqual(status, 0)
            self.assertIn("fast-forwarded 1 upstream commit", output)
            self.assertTrue((local / "new.txt").is_file())

    def test_start_refuses_a_dirty_checkout(self):
        with TemporaryDirectory() as folder:
            _remote, local, _other = _clones(Path(folder))
            (local / "base.txt").write_text("changed\n", encoding="utf-8")
            status, output = _run(sync_repo._start, local)
            self.assertEqual(status, 1)
            self.assertIn("working tree has changes", output)

    def test_start_refuses_a_diverged_checkout(self):
        with TemporaryDirectory() as folder:
            _remote, local, other = _clones(Path(folder))
            _commit(local, "local.txt", "local\n")
            _commit(other, "remote.txt", "remote\n")
            _git(other, "push")
            status, output = _run(sync_repo._start, local)
            self.assertEqual(status, 1)
            self.assertIn("diverged", output)

    def test_prepush_refuses_a_branch_behind_upstream(self):
        with TemporaryDirectory() as folder:
            _remote, local, other = _clones(Path(folder))
            _commit(other, "remote.txt", "remote\n")
            _git(other, "push")
            status, output = _run(sync_repo.prepush, local)
            self.assertEqual(status, 1)
            self.assertIn("rebase before pushing", output)

    def test_prepare_push_rebases_local_commits_without_a_merge_commit(self):
        with TemporaryDirectory() as folder:
            _remote, local, other = _clones(Path(folder))
            _commit(local, "local.txt", "local\n")
            _commit(other, "remote.txt", "remote\n")
            _git(other, "push")
            status, output = _run(sync_repo.prepare_push, local)
            self.assertEqual(status, 0)
            self.assertIn("rebased 1 local commit", output)
            self.assertEqual(_git(local, "rev-list", "--merges", "@{upstream}..HEAD"), "")
            self.assertEqual(_git(local, "rev-parse", "HEAD^").strip(), _git(local, "rev-parse", "@{upstream}").strip())


if __name__ == "__main__":
    unittest.main()
