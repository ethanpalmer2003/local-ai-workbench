"""New benchmark runs sort under an OS-and-adapter segment above the outcome folder."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from scripts.benchmarks.shared import paths
from scripts.config import project_config as project_cfg
from scripts.tests.shared.paths import CasePaths


class PlatformSegmentTests(unittest.TestCase):
    def setUp(self):
        paths._platform_segment.cache_clear()

    def test_the_segment_names_the_os_and_adapter_size(self):
        snapshot = SimpleNamespace(total_mb=16176.0)
        segment = paths._platform_segment(lambda: snapshot)
        self.assertRegex(segment, r"^[a-z0-9]+(-\d+gb|-nogpu)$")
        self.assertTrue(segment.endswith("-16gb"))

    def test_a_new_run_sorts_under_the_platform_segment(self):
        snapshot = SimpleNamespace(total_mb=16176.0)

        def read_snapshot():
            return snapshot

        with tempfile.TemporaryDirectory() as folder:
            run = paths.BenchmarkPaths("scripts/benchmarks/media_inputs/sdcpp/image_backend_compare.py").new_run(
                output_root=Path(folder), snapshot=read_snapshot
            )
            parts = run.root.relative_to(Path(folder)).parts
            self.assertEqual(parts[0], "media_inputs")
            self.assertEqual(parts[1], "sdcpp")
            self.assertEqual(parts[2], "image_backend_compare")
            self.assertEqual(parts[3], paths._platform_segment(read_snapshot))
            self.assertEqual(parts[4], "unreviewed")


def _run(outcome: Path, day: str, stamp: str) -> Path:
    run = outcome / day / stamp
    run.mkdir(parents=True)
    return run


class PruneGroupTests(unittest.TestCase):
    def test_replacement_keeps_only_the_newest_runs(self):
        with tempfile.TemporaryDirectory() as folder:
            outcome = Path(folder) / "unreviewed"
            oldest = _run(outcome, "2026-01-01", "1000000000000001")
            middle = _run(outcome, "2026-01-01", "1000000000000002")
            newer = _run(outcome, "2026-01-02", "1000000000000003")
            newest = _run(outcome, "2026-01-02", "1000000000000004")
            paths._prune_group(outcome, keep=2, cited=frozenset())
            self.assertFalse(oldest.exists())
            self.assertFalse(middle.exists())
            self.assertTrue(newer.exists())
            self.assertTrue(newest.exists())
            self.assertFalse((outcome / "2026-01-01").exists())

    def test_a_cited_run_survives_replacement(self):
        with tempfile.TemporaryDirectory() as folder:
            outcome = Path(folder) / "unreviewed"
            cited = _run(outcome, "2026-01-01", "1000000000000001")
            _run(outcome, "2026-01-02", "1000000000000002")
            _run(outcome, "2026-01-02", "1000000000000003")
            paths._prune_group(outcome, keep=1, cited=frozenset({cited.name}))
            self.assertTrue(cited.exists())
            self.assertEqual(len(list(outcome.rglob("100000000000000*"))), 2)


class CaseRoutingTests(unittest.TestCase):
    def test_only_probes_keep_permanent_test_evidence(self):
        probes = CasePaths(str(project_cfg.TEST_CASES_DIR / "probes/live_probe.py"))
        self.assertFalse(probes.frequent)
        self.assertEqual(probes._root, project_cfg.TEST_OUTPUT_DIR)

    def test_every_other_category_writes_to_the_pruned_temp_tree(self):
        for category in ("shared", "suites", "audiocpp", "strata", "review"):
            with self.subTest(category=category):
                case = CasePaths(str(project_cfg.TEST_CASES_DIR / category / "some_case.py"))
                self.assertTrue(case.frequent)
                self.assertEqual(case._root, project_cfg.TEMP_RUNS_DIR)


if __name__ == "__main__":
    unittest.main()
