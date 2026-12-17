"""The import-floor rules and their baseline."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts.review.audit import import_floors


class ImportFloorTests(unittest.TestCase):
    def test_unclassified_top_level_area_is_reported_and_fails_the_check(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("config", "new_area", "tests", "__pycache__"):
                (root / name).mkdir()
            self.assertEqual(import_floors.unclassified_areas(root), ["new_area"])
            baseline = Path(folder) / "baseline.json"
            baseline.write_text(json.dumps({"edges": []}), encoding="utf-8")
            with (
                patch.object(import_floors, "unclassified_areas", return_value=["new_area"]),
                patch.object(import_floors, "census", return_value=set()),
                patch.object(import_floors, "BASELINE", baseline),
            ):
                self.assertEqual(import_floors.check(), 1)

    def test_every_live_top_level_area_is_classified(self):
        self.assertEqual(import_floors.unclassified_areas(), [])

    def test_the_floor_never_imports_production_or_tests(self):
        self.assertTrue(import_floors.crossed("shared", "launchers"))
        self.assertTrue(import_floors.crossed("config", "review"))
        self.assertTrue(import_floors.crossed("shared", "tests"))
        self.assertFalse(import_floors.crossed("shared", "config"))

    def test_production_never_imports_tests(self):
        for area in ("launchers", "download", "benchmarks", "tools", "review"):
            with self.subTest(area=area):
                self.assertTrue(import_floors.crossed(area, "tests"))

    def test_tools_sit_below_review(self):
        self.assertTrue(import_floors.crossed("tools", "review"))
        self.assertFalse(import_floors.crossed("review", "tools"))

    def test_download_never_imports_launchers(self):
        self.assertTrue(import_floors.crossed("download", "launchers"))
        self.assertFalse(import_floors.crossed("launchers", "download"))

    def test_same_area_and_parent_edges_do_not_count(self):
        self.assertEqual(
            import_floors.crossing_edges([("scripts.review.checks.layout", "scripts.review.checks.layout")]), set()
        )
        self.assertEqual(import_floors.crossing_edges([("scripts.shared.tables", "scripts.shared")]), set())
        self.assertEqual(
            import_floors.crossing_edges([("scripts.shared.tables", "scripts.tests.shared.paths")]),
            {"scripts.shared.tables -> scripts.tests.shared.paths"},
        )

    def test_only_new_edges_fail_and_removed_ones_are_reported_stale(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        baseline = Path(folder.name) / "baseline.json"
        accepted = {"scripts.shared.tables -> scripts.tests.shared.paths"}
        baseline.write_text(json.dumps({"edges": sorted(accepted)}), encoding="utf-8")
        with (
            patch.object(import_floors, "BASELINE", baseline),
            patch.object(import_floors, "census", return_value=accepted),
        ):
            self.assertEqual(import_floors.check(), 0)
        with (
            patch.object(import_floors, "BASELINE", baseline),
            patch.object(
                import_floors,
                "census",
                return_value=accepted | {"scripts.config.comfyui.verify_node -> scripts.shared.section_output"},
            ),
        ):
            self.assertEqual(import_floors.check(), 1)
        with (
            patch.object(import_floors, "BASELINE", baseline),
            patch.object(import_floors, "census", return_value=set()),
        ):
            self.assertEqual(import_floors.check(), 0)


if __name__ == "__main__":
    unittest.main()
