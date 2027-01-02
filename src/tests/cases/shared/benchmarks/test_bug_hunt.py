"""The bug-hunt sandbox reproduces its defect, hides its solution, and grades the repair."""

import argparse
import shutil
import tempfile
import unittest
from pathlib import Path

from src.benchmarks.bug_hunt import runner, sandbox
from src.benchmarks.bug_hunt.bugs import BUGS
from src.config import project_config as project_cfg
from src.config.shared import contexts
from src.tests import scoped_selection
from src.tests.shared.model_free import fixture_processes


class BugHuntSandboxTests(unittest.TestCase):
    def test_replace_once_refuses_a_missing_or_ambiguous_anchor(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.py"
            path.write_text("value = 1\n", encoding="utf-8")
            sandbox.replace_once(path, "value = 1", "value = 2")
            self.assertEqual(path.read_text(encoding="utf-8"), "value = 2\n")
            with self.assertRaisesRegex(RuntimeError, "found 0"):
                sandbox.replace_once(path, "value = 1", "value = 3")
            path.write_text("value = 2\nvalue = 2\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "found 2"):
                sandbox.replace_once(path, "value = 2", "value = 3")

    def test_each_demo_reproduces_then_the_check_passes_after_the_repair(self):
        for name, bug in BUGS.items():
            with self.subTest(bug=name), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                (root / "src" / "shared").mkdir(parents=True)
                (root / "src" / "__init__.py").write_text("", encoding="utf-8")
                (root / "src" / "shared" / "__init__.py").write_text("", encoding="utf-8")
                for relative in (
                    "src/config/__init__.py",
                    "src/config/shared/framework_taxonomy.py",
                    "src/config/shared/default_stack.py",
                    "src/config/shared/inference_engines.py",
                    "src/config/shared/inference_engines.yaml",
                    "src/config/shared/yaml_records.py",
                ):
                    destination = root / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(project_cfg.BASE_DIR / relative, destination)
                target = root / bug.path
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(project_cfg.BASE_DIR / bug.path, target)

                sandbox.apply_bug(root, bug)
                with fixture_processes():
                    failed = sandbox.run_python(root, bug.repro)
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn("AssertionError", failed.stdout + failed.stderr)

                shutil.copy2(project_cfg.BASE_DIR / bug.path, target)
                with fixture_processes():
                    passed = sandbox.run_python(root, bug.check)
                self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
                self.assertIn("all checks passed", passed.stdout)

    def test_the_selection_table_names_every_bug_target(self):
        """the selector cannot follow a path string into a copy, so it keeps a table instead. This holds it honest."""
        self.assertEqual(scoped_selection.BUG_TARGET_PATHS, frozenset(bug.path for bug in BUGS.values()))

    def test_the_reported_error_is_the_exception_line_not_the_repro_source(self):
        output = 'Traceback (most recent call last):\n  File "<string>", line 9\nAssertionError: a same-length edit left the tree fingerprint unchanged\n'
        self.assertEqual(
            sandbox.last_error_line(output), "AssertionError: a same-length edit left the tree fingerprint unchanged"
        )

    def test_the_leak_scan_finds_the_fixed_source_and_the_real_root(self):
        bug = BUGS["staleness-size"]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "notes.md").write_text(bug.old, encoding="utf-8")
            (root / "path.md").write_text(str(project_cfg.BASE_DIR), encoding="utf-8")
            issues = sandbox.leak_candidates(root, bug)
            self.assertEqual(len(issues), 2)

    def test_changed_paths_separates_added_modified_and_removed(self):
        before = {"a.py": "1", "b.py": "2", "c.py": "3"}
        after = {"a.py": "1", "b.py": "4", "d.py": "5"}
        self.assertEqual(
            sandbox.changed_paths(before, after), {"added": ["d.py"], "modified": ["b.py"], "removed": ["c.py"]}
        )

    def test_bug_hunt_context_floor_is_whole_repo_work(self):
        self.assertGreaterEqual(contexts.REPO_WORK, 65536)
        self.assertEqual(runner.repo_context(str(contexts.REPO_WORK)), contexts.REPO_WORK)
        with self.assertRaises(argparse.ArgumentTypeError):
            runner.repo_context(str(contexts.REPO_WORK - 1))

    def test_bug_hunt_parser_defaults_to_the_repo_work_context(self):
        args = runner.build_parser().parse_args(["--bug", "staleness-large", "--prepare-only"])
        self.assertEqual(args.context_window, contexts.REPO_WORK)

    def test_context_from_models_reads_common_server_shapes(self):
        self.assertEqual(runner.context_from_models({"data": [{"id": "m", "meta": {"n_ctx": 65536}}]}, "m"), 65536)
        self.assertEqual(runner.context_from_models({"data": [{"id": "m", "context_length": 98304}]}, "m"), 98304)
        self.assertEqual(runner.context_from_models({"data": [{"id": "m", "max_model_len": 65536}]}, "m"), 65536)
        self.assertEqual(runner.context_from_models({"data": [{"id": "m", "meta": {"n_ctx": "65536"}}]}, "m"), 65536)
        self.assertIsNone(runner.context_from_models({"data": [{"id": "m"}]}, "m"))


if __name__ == "__main__":
    unittest.main()
