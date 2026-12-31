"""Linux GPU memory snapshots: ROCm tools first, amdgpu sysfs counters as the fallback."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from scripts.launchers.runtime.linux import gpu_memory


class LinuxGpuMemoryTests(unittest.TestCase):
    def test_sysfs_snapshot_picks_the_largest_card(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name, total, used in (("card0", 512 * 1024**2, 26_000_000), ("card1", 16 * 1024**3, 690_000_000)):
                device = root / name / "device"
                device.mkdir(parents=True)
                (device / "mem_info_vram_total").write_text(str(total), encoding="utf-8")
                (device / "mem_info_vram_used").write_text(str(used), encoding="utf-8")
            (root / "card0-DP-1").mkdir()
            with mock.patch("scripts.launchers.runtime.linux.gpu_memory.SYSFS_DRM", root):
                snapshot = gpu_memory.sysfs_snapshot()
        self.assertIsNotNone(snapshot)
        assert snapshot is not None
        self.assertEqual(snapshot.adapter_id, "card1")
        self.assertAlmostEqual(snapshot.total_mb, 16 * 1024, places=3)
        self.assertAlmostEqual(snapshot.used_mb, 690_000_000 / 1024**2, places=3)

    def test_sysfs_snapshot_without_amdgpu_counters_is_none(self):
        with (
            TemporaryDirectory() as folder,
            mock.patch("scripts.launchers.runtime.linux.gpu_memory.SYSFS_DRM", Path(folder)),
        ):
            self.assertIsNone(gpu_memory.sysfs_snapshot())

    def test_rocm_snapshot_falls_back_to_sysfs_when_tools_are_missing(self):
        with (
            mock.patch("scripts.launchers.runtime.linux.gpu_memory._get_rocm_memory", return_value=None),
            mock.patch(
                "scripts.launchers.runtime.linux.gpu_memory._sysfs_memory", return_value=(100.0, 16000.0, "card1")
            ),
        ):
            snapshot = gpu_memory.rocm_snapshot()
        assert snapshot is not None
        self.assertEqual(snapshot.used_mb, 100.0)
        self.assertEqual(snapshot.total_mb, 16000.0)
        self.assertEqual(snapshot.adapter_id, "card1")


if __name__ == "__main__":
    unittest.main()
