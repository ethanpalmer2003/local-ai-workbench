"""New benchmark runs sort under an OS-and-adapter segment above the outcome folder."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.benchmarks.shared import paths
from scripts.config import project_config as project_cfg


class PlatformSegmentTests(unittest.TestCase):
    def setUp(self):
        paths.platform_segment.cache_clear()

    def test_the_segment_names_the_os_and_adapter_size(self):
        snapshot = SimpleNamespace(total_mb=16176.0)
        with patch.object(paths, "get_gpu_memory_snapshot", return_value=snapshot):
            segment = paths.platform_segment()
        self.assertRegex(segment, r"^[a-z0-9]+(-\d+gb|-nogpu)$")
        self.assertTrue(segment.endswith("-16gb"))

    def test_a_new_run_sorts_under_the_platform_segment(self):
        snapshot = SimpleNamespace(total_mb=16176.0)
        with tempfile.TemporaryDirectory() as folder:
            with (
                patch.object(project_cfg, "BENCHMARK_OUTPUT_DIR", Path(folder)),
                patch.object(paths, "get_gpu_memory_snapshot", return_value=snapshot),
            ):
                run = paths.BenchmarkPaths("scripts/benchmarks/media_inputs/sdcpp/image_backend_compare.py").new_run()
            parts = run.root.relative_to(Path(folder)).parts
            self.assertEqual(parts[0], "media_inputs")
            self.assertEqual(parts[1], "sdcpp")
            self.assertEqual(parts[2], "image_backend_compare")
            self.assertEqual(parts[3], paths.platform_segment())
            self.assertEqual(parts[4], "unreviewed")


if __name__ == "__main__":
    unittest.main()
