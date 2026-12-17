"""The tree listing asks git once, flags an expensive unignored tree and never walks without `--measure`."""

import io
import subprocess
import unittest
from collections.abc import Callable
from contextlib import redirect_stdout
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.review.tools import tree_sizes


class TreeSizesTests(unittest.TestCase):
    root = project_cfg.BASE_DIR / "harness"

    def _run(
        self,
        arguments: list[str],
        roots: list[Path],
        ignored: set[Path],
        size_reader: Callable[[Path], tuple[int, int]] | None = None,
    ) -> tuple[int, str]:
        output = io.StringIO()
        with redirect_stdout(output):
            status = tree_sizes.main(
                arguments, roots_provider=lambda: roots, ignore_provider=lambda _roots: ignored, size_reader=size_reader
            )
        return status, output.getvalue()

    def test_no_paths_asks_git_nothing(self):
        calls: list[list[str]] = []

        def runner(command: list[str], **_kwargs: object):
            calls.append(command)
            return subprocess.CompletedProcess(args=command, returncode=0, stdout=b"")

        self.assertEqual(tree_sizes._ignored([], runner=runner), set())
        self.assertEqual(calls, [])

    def test_git_output_maps_back_to_absolute_paths(self):
        completed = subprocess.CompletedProcess(args=[], returncode=1, stdout=b"data\x00state\x00")
        found = tree_sizes._ignored([project_cfg.BASE_DIR / "data"], runner=lambda *_args, **_kwargs: completed)
        self.assertEqual(found, {project_cfg.BASE_DIR / "data", project_cfg.BASE_DIR / "state"})

    def test_measure_returns_the_inventory_walk(self):
        measured: list[Path] = []

        def totals(root: Path) -> tuple[int, int]:
            measured.append(root)
            return 7, 11

        self.assertEqual(tree_sizes._measure(self.root, tree_totals=totals), (7, 11))
        self.assertEqual(measured, [self.root])

    def test_default_pass_lists_without_measuring(self):
        measured: list[Path] = []

        def size_reader(root: Path) -> tuple[int, int]:
            measured.append(root)
            return 1, 1

        status, output = self._run([], [self.root], set(), size_reader=size_reader)
        self.assertEqual(measured, [])
        self.assertEqual(status, 0)
        self.assertIn("ignored=False  harness", output)

    def test_a_covered_tree_is_not_flagged(self):
        status, output = self._run(
            ["--measure"], [self.root], {self.root}, size_reader=lambda _root: (30_000, 600_000_000)
        )
        self.assertEqual(status, 0)
        self.assertIn("ignored=True", output)
        self.assertNotIn("[WARN]", output)

    def test_an_expensive_unignored_tree_fails_the_run(self):
        status, output = self._run(["--measure"], [self.root], set(), size_reader=lambda _root: (30_000, 600_000_000))
        self.assertEqual(status, 1)
        self.assertIn("[WARN] harness is expensive and not ignored", output)

    def test_a_small_unignored_tree_passes(self):
        status, output = self._run(["--measure"], [self.root], set(), size_reader=lambda _root: (5, 1_000))
        self.assertEqual(status, 0)
        self.assertIn("0.00 GB", output)


if __name__ == "__main__":
    unittest.main()
