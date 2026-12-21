"""State cleanup removes only old leftovers, and the model cache is pruned one folder at a time."""

import json
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path

from scripts.tools.maintenance import state_cleanup


class StateCleanupTests(unittest.TestCase):
    def root(self) -> Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return Path(folder.name)

    @staticmethod
    def age(path: Path, days: float) -> None:
        stamp = time.time() - days * 86400
        os.utime(path, (stamp, stamp))

    def test_only_entries_older_than_the_cutoff_are_pruned(self):
        root = self.root()
        old, new = root / "_MEI1", root / "_MEI2"
        old.mkdir()
        new.mkdir()
        (old / "payload.bin").write_bytes(b"x")
        self.age(old, 8)
        count, freed = state_cleanup._prune("_MEI*", root, time.time() - 7 * 86400, False)
        self.assertEqual(count, 1)
        self.assertGreater(freed, 0)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())

    def test_old_run_staging_is_pruned_but_recent_staging_and_reports_stay(self):
        root = self.root()
        old_run = root / "probes" / "case" / "unreviewed" / "2026-01-01" / "1000000000000000001"
        new_run = root / "probes" / "case" / "unreviewed" / "2026-01-01" / "1999999999999999999"
        for run in (old_run, new_run):
            (run / "temp").mkdir(parents=True)
            (run / "temp" / "staged.bin").write_bytes(b"x" * 10)
            (run / "artifacts").mkdir()
            (run / "artifacts" / "report.json").write_text("{}", encoding="utf-8")
        empty = self.root()
        count, freed = state_cleanup._prune_run_temps(time.time() - 7 * 86400, dry_run=False, roots=(root, empty))
        self.assertEqual(count, 1)
        self.assertGreater(freed, 0)
        self.assertFalse((old_run / "temp").exists())
        self.assertTrue((old_run / "artifacts" / "report.json").is_file())
        self.assertTrue((new_run / "temp" / "staged.bin").is_file())

    def test_scratch_prunes_by_age_without_touching_the_sibling_test_runs_tree(self):
        scratch = self.root() / "temp" / "scratch"
        scratch.mkdir(parents=True)
        old = scratch / "stale.bin"
        new = scratch / "fresh.bin"
        old.write_bytes(b"old")
        new.write_bytes(b"new")
        self.age(old, 40)
        count, freed = state_cleanup._prune_scratch_files(time.time() - 30 * 86400, False, root=scratch)
        self.assertEqual(count, 1)
        self.assertGreater(freed, 0)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())

    def test_tool_caches_prune_only_files_past_the_age_cutoff(self):
        root = self.root()
        cache = root / "bun" / "cache"
        cache.mkdir(parents=True)
        old = cache / "old.pkg"
        new = cache / "new.pkg"
        old.write_bytes(b"old")
        new.write_bytes(b"new")
        self.age(old, 40)
        count, freed = state_cleanup._prune_cache_dirs(time.time() - 30 * 86400, False, (cache,))
        self.assertEqual(count, 1)
        self.assertGreater(freed, 0)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())

    def test_path_size_counts_a_file_and_a_tree_and_survives_a_missing_path(self):
        root = self.root()
        (root / "one.bin").write_bytes(b"x" * 4)
        nested = root / "tree" / "deeper"
        nested.mkdir(parents=True)
        (nested / "two.bin").write_bytes(b"y" * 6)
        self.assertEqual(state_cleanup.path_size(root / "one.bin"), 4)
        self.assertEqual(state_cleanup.path_size(root / "tree"), 6)
        self.assertEqual(state_cleanup.path_size(root / "absent"), 0)

    def test_a_dry_run_reports_without_removing(self):
        root = self.root()
        folder = root / "_MEI3"
        folder.mkdir()
        self.age(folder, 8)
        count, _ = state_cleanup._prune("_MEI*", root, time.time() - 7 * 86400, True)
        self.assertEqual(count, 1)
        self.assertTrue(folder.exists())

    def test_a_failed_removal_is_not_counted_as_freed_space(self):
        root = self.root()
        folder = root / "_MEI4"
        folder.mkdir()
        (folder / "payload.bin").write_bytes(b"x")
        self.age(folder, 8)
        count, freed = state_cleanup._prune("_MEI*", root, time.time() - 7 * 86400, False, remover=lambda _path: False)
        self.assertEqual((count, freed), (0, 0))
        self.assertTrue(folder.exists())

    def test_old_hub_partials_are_pruned_without_touching_complete_snapshots(self):
        hub = self.root() / "hub"
        partial_only = hub / "models--old--repo" / "snapshots" / "rev1"
        mixed = hub / "models--mixed--repo" / "snapshots" / "rev2"
        fresh = hub / "models--fresh--repo" / "snapshots" / "rev3"
        for folder in (partial_only, mixed, fresh):
            folder.mkdir(parents=True)
        old = partial_only / "weights.gguf.partial"
        old.write_bytes(b"x" * 10)
        manifest = partial_only / ".download_manifest.json"
        manifest.write_text("{}", encoding="utf-8")
        mixed_partial = mixed / "weights.gguf.partial"
        mixed_partial.write_bytes(b"y" * 10)
        mixed_complete = mixed / "other.gguf"
        mixed_complete.write_bytes(b"z" * 10)
        fresh_partial = fresh / "weights.gguf.partial"
        fresh_partial.write_bytes(b"w" * 10)
        for path in (old, manifest, mixed_partial):
            self.age(path, 8)
        count, freed = state_cleanup._prune_hub_partials(time.time() - 7 * 86400, False, root=hub)
        self.assertEqual(count, 2)
        self.assertGreater(freed, 0)
        self.assertFalse(partial_only.exists())
        self.assertFalse((hub / "models--old--repo").exists())
        self.assertFalse(mixed_partial.exists())
        self.assertTrue(mixed_complete.exists())
        self.assertTrue(fresh_partial.exists())
        self.assertTrue((hub / "models--fresh--repo").exists())

    def test_the_model_cache_prunes_direct_children_only(self):
        cache = self.root() / "audiocpp-gguf" / "abc"
        cache.mkdir(parents=True)
        blob = cache / "model.bin"
        blob.write_bytes(b"x")
        self.age(blob, 40)
        count, _ = state_cleanup._prune("*", cache, time.time() - 30 * 86400, False, recursive=False)
        self.assertEqual(count, 1)
        self.assertFalse(blob.exists())
        self.assertTrue(cache.is_dir())

    def test_gate_reports_keep_the_latest_two(self):
        root = self.root()
        generated = root / "generated"
        reports = generated / "code_review"
        reports.mkdir(parents=True)
        for name in ("1", "2", "3"):
            (reports / name).mkdir()
        count, _ = state_cleanup._prune_review_reports(False, root=reports)
        self.assertEqual(count, 1)
        self.assertEqual(sorted(item.name for item in reports.iterdir()), ["2", "3"])

    def test_gate_logs_for_unpushed_commits_survive_the_retention_cap(self):
        root = self.root()
        for name, tree in (("1.json", "old"), ("2.json", "t2"), ("3.json", "t3"), ("4.json", "t4")):
            (root / name).write_text(
                json.dumps({"stage": "commit", "tree": tree, "changed": ["scripts/a.py"]}), encoding="utf-8"
            )
        count, _ = state_cleanup._prune_review_logs(False, root=root, unpushed=lambda: [("old", ["scripts/a.py"])])
        self.assertEqual(count, 1)
        self.assertEqual(sorted(item.name for item in root.iterdir()), ["1.json", "3.json", "4.json"])

    def test_launch_scratch_keeps_in_extractions_and_new_entries(self):
        root = self.root()
        old, new, extraction = root / "old", root / "new", root / "_MEI9"
        for folder in (old, new, extraction):
            folder.mkdir()
            (folder / "payload.bin").write_bytes(b"x")
        self.age(old, 9)
        self.age(extraction, 9)
        count, _ = state_cleanup._prune_launch_cache(time.time() - 7 * 86400, False, root=root)
        self.assertEqual(count, 1)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())
        self.assertTrue(extraction.exists())

    def test_extractions_keep_the_newest_few_whatever_their_age(self):
        root = self.root()
        created = []
        for index in range(5):
            folder = root / f"_MEI{index}"
            folder.mkdir()
            (folder / "payload.bin").write_bytes(b"x")
            created.append(folder)
        count, _ = state_cleanup._prune_extractions(root, False, keep=2, min_age_hours=0)
        self.assertEqual(count, 3)
        remaining = sorted(item.name for item in root.iterdir())
        self.assertEqual(remaining, ["_MEI3", "_MEI4"])

    def test_a_young_extraction_is_never_pruned(self):
        """a running child owns its extraction, so the count bound cannot reach it."""
        root = self.root()
        for index in range(4):
            (root / f"_MEI{index}").mkdir()
        count, _ = state_cleanup._prune_extractions(root, False, keep=1)
        self.assertEqual(count, 0)
        self.assertEqual(len(list(root.iterdir())), 4)

    def test_an_extraction_that_vanishes_during_scanning_does_not_abort_the_prune(self):
        root = self.root()
        surviving = root / "_MEI1"
        surviving.mkdir()
        (surviving / "payload.bin").write_bytes(b"x")
        self.age(surviving, 8)
        count, _ = state_cleanup._prune_extractions(
            root, False, keep=0, min_age_hours=0, collect=lambda _root: [root / "_MEImissing", surviving]
        )
        self.assertEqual(count, 1)
        self.assertFalse(surviving.exists())

    def _suite_case(self, root: Path, runs: int) -> Path:
        """The layout a suite writes under the runs root: <suite>/<case>/unreviewed/<date>/<epoch>/{artifacts,logs,temp}."""
        case = root / "temp" / "runs" / "suites" / "frameworks_smoke" / "unreviewed" / "2026-11-24"
        for index in range(runs):
            run = case / str(1795578000000000000 + index)
            (run / "artifacts").mkdir(parents=True)
            (run / "artifacts" / "report.json").write_text("{}", encoding="utf-8")
            (run / "logs").mkdir()
            (run / "temp").mkdir()
        return case

    def test_suite_runs_keep_the_newest_few_per_case_whatever_their_age(self):
        root = self.root()
        case = self._suite_case(root, 6)
        count, _ = state_cleanup._prune_suite_runs(False, root=root / "temp" / "runs")
        self.assertEqual(count, 3)
        kept = sorted(item.name for item in case.iterdir())
        self.assertEqual(kept, [str(1795578000000000000 + index) for index in (3, 4, 5)])

    def test_the_count_bound_spans_dates_and_a_date_that_empties_leaves(self):
        root = self.root()
        outcome = root / "temp" / "runs" / "suites" / "frameworks_smoke" / "unreviewed"
        for day, base in (("2026-11-22", 1795444000000000000), ("2026-11-23", 1795530000000000000)):
            for index in range(3):
                (outcome / day / str(base + index) / "artifacts").mkdir(parents=True)
        count, _ = state_cleanup._prune_suite_runs(False, root=root / "temp" / "runs")
        self.assertEqual(count, 3)
        self.assertEqual(sorted(item.name for item in outcome.iterdir()), ["2026-11-23"])
        self.assertEqual(len(list((outcome / "2026-11-23").iterdir())), 3)

    def test_stray_scratch_files_and_folders_leave_but_the_suite_root_stays(self):
        root = self.root()
        scratch = root / "temp" / "scratch"
        test_runs = root / "temp" / "test-runs"
        scratch.mkdir(parents=True)
        test_runs.mkdir(parents=True)
        old, new = scratch / "probe.py", scratch / "fresh.py"
        for path in (old, new):
            path.write_text("print()", encoding="utf-8")
        stale = scratch / "staged-model"
        (stale / "weights").mkdir(parents=True)
        (stale / "weights" / "shard.gguf").write_bytes(b"x" * 64)
        self.age(old, 9)
        self.age(stale, 9)
        count, _ = state_cleanup._prune_scratch_files(time.time() - 7 * 86400, False, root=scratch)
        self.assertEqual(count, 2)
        self.assertFalse(old.exists())
        self.assertFalse(stale.exists())
        self.assertTrue(new.exists())
        self.assertTrue(test_runs.is_dir())

    def test_a_read_only_entry_does_not_stop_the_folder_removal(self):
        folder = self.root() / "locked"
        folder.mkdir()
        target = folder / "object"
        target.write_bytes(b"x")
        target.chmod(stat.S_IREAD)
        self.assertTrue(state_cleanup._remove(folder))
        self.assertFalse(folder.exists())

    def test_the_cache_cap_empties_old_entries_and_leaves_the_launch_scratch(self):
        root = self.root()
        cache = root / "cache"
        launch = root / "temp" / "launch"
        old_entry = cache / "uv" / "wheel.whl"
        new_entry = cache / "ruff" / "cache.bin"
        live = launch / "audiocpp-gguf" / "weights.gguf"
        for path in (old_entry, new_entry, live):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")
        self.age(old_entry, 40)
        self.age(live, 40)
        count, _ = state_cleanup._prune_cache_root(time.time() - 30 * 86400, False, state_dir=root)
        self.assertEqual(count, 1)
        self.assertFalse(old_entry.exists())
        self.assertFalse((cache / "uv").exists())
        self.assertTrue(new_entry.exists())
        self.assertTrue(live.exists())

    def test_stale_framework_cache_files_are_pruned_and_fresh_ones_stay(self):
        root = self.root()
        old = root / "cache" / "old.bin"
        fresh = root / "cache" / "new.bin"
        old.parent.mkdir(parents=True)
        old.write_bytes(b"x")
        fresh.write_bytes(b"y")
        self.age(old, 40)
        count, freed = state_cleanup._prune_cache_dirs(time.time() - 30 * 86400, False, (root / "cache",))
        self.assertEqual(count, 1)
        self.assertGreater(freed, 0)
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists())

    def test_the_clear_flag_drops_both_extraction_bounds(self):
        self.assertEqual(state_cleanup._extraction_limits(False), {"keep": 2, "min_age_hours": 24})
        self.assertEqual(state_cleanup._extraction_limits(True), {"keep": 0, "min_age_hours": 0})

    def test_log_retention_keeps_the_newest_by_time_not_by_name(self):
        root = self.root()
        older = root / "a-vulkan.log"
        newer = root / "index-refresh.log"
        older.write_text("x", encoding="utf-8")
        newer.write_text("x", encoding="utf-8")
        self.age(older, 2)
        self.age(newer, 0.01)
        self.assertEqual(state_cleanup._stale_by_time([older, newer], 1), [older])


if __name__ == "__main__":
    unittest.main()
