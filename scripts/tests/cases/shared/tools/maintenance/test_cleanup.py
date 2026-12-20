"""The cleanup keeps what a decision cites and weights history by how expensive a run was."""

import io
import os
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.config import project_config as project_cfg
from scripts.tools.maintenance import cleanup, state_cleanup


def _run(root: Path, area: str, stamp: str, age_days: int) -> Path:
    """Create a run directory two levels under `area` with a chosen age."""
    run = root / area / "case" / "unreviewed" / stamp
    run.mkdir(parents=True)
    old = time.time() - age_days * 86_400
    os.utime(run, (old, old))
    return run


class CleanupTests(unittest.TestCase):
    def test_a_cheap_run_keeps_only_the_newest(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            newest = _run(root, "runs/tests/suites", "1794769213228859901", 30)
            older = _run(root, "runs/tests/suites", "1794769213228859900", 30)
            stale = cleanup.superseded([newest, older], set())
        self.assertEqual(stale, [older])

    def test_an_expensive_run_keeps_more_history(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            runs = [_run(root, "data/benchmarks/koboldcpp", f"17947692132288599{index:02d}", 200) for index in range(6)]
            stale = cleanup.superseded(runs, set())
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0], sorted(runs, key=lambda path: path.name)[0])

    def test_a_cited_run_is_never_superseded(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            newest = _run(root, "runs/tests/suites", "1794769213228859901", 30)
            cited = _run(root, "runs/tests/suites", "1794769213228859900", 30)
            stale = cleanup.superseded([newest, cited], {cited.name})
        self.assertEqual(stale, [])

    def test_a_recent_run_is_left_alone(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            newest = _run(root, "runs/tests/suites", "1794769213228859901", 1)
            recent = _run(root, "runs/tests/suites", "1794769213228859900", 1)
            stale = cleanup.superseded([newest, recent], set())
        self.assertEqual(stale, [])

    def test_the_cost_class_follows_the_area(self):
        self.assertTrue(cleanup._expensive(project_cfg.BASE_DIR / "data/benchmarks/a/b/1"))
        self.assertTrue(cleanup._expensive(project_cfg.BASE_DIR / "runs/tests/probes/a/b/1"))
        self.assertFalse(cleanup._expensive(project_cfg.BASE_DIR / "runs/tests/suites/a/b/1"))

    def test_a_vanished_run_counts_as_stale(self):
        self.assertGreater(cleanup._age_days(Path("nowhere") / "1"), 1000)

    def test_a_read_only_file_inside_a_trash_day_does_not_stop_the_emptying(self):
        with TemporaryDirectory() as temporary:
            trash = Path(temporary) / "trash"
            stale = trash / "2020-01-01" / "cleanup" / ".git" / "objects"
            stale.mkdir(parents=True)
            blocked = stale / "read-only-object"
            blocked.write_text("object", encoding="utf-8")
            os.chmod(blocked, 0o444)
            self.assertEqual(cleanup._empty_trash(1, trash_root=trash), 1)
            self.assertFalse((trash / "2020-01-01").exists())

    def test_a_locked_tree_is_reported_and_left_for_the_next_prune(self):
        with TemporaryDirectory() as temporary:
            trash = Path(temporary) / "trash"
            stale = trash / "2020-01-01"
            stale.mkdir(parents=True)
            (stale / "held.txt").write_text("held", encoding="utf-8")

            def refuses(_path, **_kwargs):
                raise OSError("locked")

            original = cleanup.shutil.rmtree
            cleanup.shutil.rmtree = refuses
            try:
                with redirect_stdout(io.StringIO()) as output:
                    removed = cleanup._empty_trash(1, trash_root=trash)
            finally:
                cleanup.shutil.rmtree = original
            self.assertEqual(removed, 0)
            self.assertTrue((trash / "2020-01-01" / "held.txt").exists())
            self.assertIn("Could not remove", output.getvalue())

    def test_a_run_the_age_rule_and_the_area_cap_both_name_is_listed_once(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            runs = [
                _run(root, "runs/tests/suites", f"17947692132288599{index:02d}", 30)
                for index in range(cleanup.MAX_RUNS_PER_AREA + 2)
            ]
            stale = cleanup.superseded(runs, set())
        self.assertEqual(len(stale), len(set(stale)))
        self.assertEqual(len(stale), cleanup.MAX_RUNS_PER_AREA + 1)

    def test_the_keep_override_reaches_the_run_rule(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            runs = [_run(root, "runs/tests/suites", f"17947692132288599{index:02d}", 30) for index in range(4)]
            kept = cleanup.superseded(runs, set(), keep=3, older_days=7)
        self.assertEqual(len(kept), 1)

    def test_empty_model_folders_are_pruned_but_hidden_caches_survive(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "speech" / "both").mkdir(parents=True)
            (root / "avalon").mkdir()
            (root / ".cache" / "x").mkdir(parents=True)
            (root / "llm").mkdir()
            (root / "llm" / "model.gguf").write_text("weights", encoding="utf-8")
            count, _freed = state_cleanup._prune_empty_model_folders(False, root=root)
            self.assertEqual(count, 3)
            self.assertFalse((root / "speech").exists())
            self.assertFalse((root / "avalon").exists())
            self.assertTrue((root / ".cache" / "x").is_dir())
            self.assertTrue((root / "llm" / "model.gguf").is_file())

    def test_state_cleanup_reports_each_action_in_dry_run_and_apply_modes(self):
        for flag, prefix in (("--dry-run", "[WOULD REMOVE]"), ("--apply", "[REMOVED]")):
            with self.subTest(flag=flag), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(
                    cleanup.main(["--state", flag], pruner=lambda *_args: ["old logs: 1 item(s), 2.0 MB"]), 0
                )
            self.assertIn(f"{prefix} old logs: 1 item(s), 2.0 MB", output.getvalue())

    def test_retention_overrides_require_the_output_selector(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            cleanup.main(["--keep", "2"])
        self.assertEqual(raised.exception.code, 2)

    def test_negative_retention_values_are_rejected(self):
        for arguments in (("--outputs", "--keep", "-1"), ("--outputs", "--older-than", "-1"), ("--empty-trash", "-1")):
            with (
                self.subTest(arguments=arguments),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as raised,
            ):
                cleanup.main(list(arguments))
            self.assertEqual(raised.exception.code, 2)

    def test_judgment_generations_keep_only_the_newest_two_per_case(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary) / "judgment"
            case = root / "encoder-pair"
            generations = []
            for index, age in enumerate((30, 20, 10)):
                generation = case / f"gen{index}"
                generation.mkdir(parents=True)
                old = time.time() - age * 86_400
                os.utime(generation, (old, old))
                generations.append(generation)
            (case / "notes.txt").write_text("loose files are not generations", encoding="utf-8")
            stale = cleanup._judgment_generations(root)
        self.assertEqual(stale, [generations[0]])

    def test_an_unreadable_directory_does_not_abort_the_walk(self):
        def locked(_path: Path):
            raise OSError("locked")

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertEqual(cleanup._run_directories(root, iterdir=locked), [])
