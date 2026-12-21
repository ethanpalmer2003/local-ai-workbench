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

    def test_temp_prunes_everything_older_than_the_cutoff(self):
        root = self.root() / "temp"
        stale = [
            root / "loose.log",
            root / "scratch" / "probe.py",
            root / "downloads" / "archive" / "shard.bin",
            root / "launch" / "_MEI1" / "payload.bin",
            root
            / "test-runs"
            / "suites"
            / "case"
            / "unreviewed"
            / "2026-01-01"
            / "1000000000000000001"
            / "artifacts"
            / "report.json",
        ]
        fresh = [
            root / "scratch" / "fresh.py",
            root / "launch" / "_MEI2" / "payload.bin",
            root
            / "test-runs"
            / "suites"
            / "case"
            / "unreviewed"
            / "2026-01-01"
            / "1999999999999999999"
            / "artifacts"
            / "report.json",
        ]
        for path in (*stale, *fresh):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")
        for path in stale:
            self.age(path, 9)
        for path in fresh:
            self.age(path, 1)
        count, freed = state_cleanup._prune_temp(time.time() - 7 * 86400, False, root=root)
        self.assertEqual(count, len(stale))
        self.assertGreater(freed, 0)
        for path in stale:
            self.assertFalse(path.exists())
        for path in fresh:
            self.assertTrue(path.exists())
        self.assertFalse((root / "downloads").exists())
        self.assertTrue((root / "launch" / "_MEI2").is_dir())
        self.assertTrue((root / "test-runs").is_dir())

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

    def test_a_temp_dry_run_reports_without_removing(self):
        root = self.root() / "temp"
        old = root / "scratch" / "stale.bin"
        old.parent.mkdir(parents=True)
        old.write_bytes(b"old")
        self.age(old, 9)
        count, freed = state_cleanup._prune_temp(time.time() - 7 * 86400, True, root=root)
        self.assertEqual(count, 1)
        self.assertGreater(freed, 0)
        self.assertTrue(old.exists())

    def test_a_read_only_entry_does_not_stop_the_folder_removal(self):
        folder = self.root() / "locked"
        folder.mkdir()
        target = folder / "object"
        target.write_bytes(b"x")
        target.chmod(stat.S_IREAD)
        self.assertTrue(state_cleanup._remove(folder))
        self.assertFalse(folder.exists())

    def test_a_read_only_file_is_removed_directly(self):
        target = self.root() / "locked.txt"
        target.write_bytes(b"x")
        target.chmod(stat.S_IREAD)
        self.assertTrue(state_cleanup._remove(target))
        self.assertFalse(target.exists())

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
        count, _ = state_cleanup._prune_cache_root(time.time() - 30 * 86400, False, cache_dir=cache)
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
