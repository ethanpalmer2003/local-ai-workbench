"""Linux GPU memory snapshots: ROCm tools first, amdgpu sysfs counters as the fallback."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from src.launchers.runtime.linux import gpu_memory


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
            with mock.patch("src.launchers.runtime.linux.gpu_memory.SYSFS_DRM", root):
                snapshot = gpu_memory.sysfs_snapshot()
                igpu = gpu_memory.igpu_memory_snapshot()
        self.assertIsNotNone(snapshot)
        assert snapshot is not None
        self.assertEqual(snapshot.adapter_id, "card1")
        assert snapshot.total_mb is not None
        self.assertAlmostEqual(snapshot.total_mb, 16 * 1024, places=3)
        self.assertAlmostEqual(snapshot.used_mb, 690_000_000 / 1024**2, places=3)
        self.assertIsNotNone(igpu)
        assert igpu is not None
        self.assertEqual(igpu.adapter_id, "card0")
        assert igpu.total_mb is not None
        self.assertAlmostEqual(igpu.total_mb, 512.0, places=3)
        self.assertAlmostEqual(igpu.used_mb, 26_000_000 / 1024**2, places=3)

    def test_sysfs_snapshot_without_amdgpu_counters_is_none(self):
        with (
            TemporaryDirectory() as folder,
            mock.patch("src.launchers.runtime.linux.gpu_memory.SYSFS_DRM", Path(folder)),
        ):
            self.assertIsNone(gpu_memory.sysfs_snapshot())

    def test_gpu_process_usage_falls_back_to_amdgpu_fdinfo(self):
        with TemporaryDirectory() as folder:
            proc = Path(folder)
            first = proc / "123" / "fdinfo"
            first.mkdir(parents=True)
            (first / "5").write_text(
                "drm-driver:\tamdgpu\ndrm-client-id:\t7\ndrm-total-vram:\t2048 KiB\ndrm-resident-vram:\t2048 KiB\n",
                encoding="utf-8",
            )
            (first / "6").write_text(
                "drm-driver:\tamdgpu\ndrm-client-id:\t7\ndrm-total-vram:\t2048 KiB\n", encoding="utf-8"
            )
            second = proc / "456" / "fdinfo"
            second.mkdir(parents=True)
            (second / "3").write_text(
                "drm-driver:\tamdgpu\ndrm-client-id:\t8\ndrm-resident-vram:\t1024 KiB\n", encoding="utf-8"
            )
            other = proc / "789" / "fdinfo"
            other.mkdir(parents=True)
            (other / "1").write_text("drm-driver:\ti915\ndrm-total-vram:\t8192 KiB\n", encoding="utf-8")
            rows = gpu_memory._fdinfo_process_vram(proc)
        self.assertEqual(
            rows,
            [
                {"pid": 123, "used_mb": 2.0, "adapter_id": "amdgpu"},
                {"pid": 456, "used_mb": 1.0, "adapter_id": "amdgpu"},
            ],
        )

    def test_fdinfo_process_vram_filters_to_the_primary_gpu(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            device = root / "devices" / "0000:03:00.0"
            device.mkdir(parents=True)
            (device / "mem_info_vram_total").write_text(str(16 * 1024**3), encoding="utf-8")
            (device / "mem_info_vram_used").write_text("0", encoding="utf-8")
            (root / "card1").mkdir()
            (root / "card1" / "device").symlink_to(device)
            proc = root / "proc"
            fdinfo = proc / "321" / "fdinfo"
            fdinfo.mkdir(parents=True)
            (fdinfo / "5").write_text(
                "drm-driver: amdgpu\ndrm-client-id: 7\ndrm-pdev: 0000:03:00.0\ndrm-resident-vram: 2048 KiB\n",
                encoding="utf-8",
            )
            (fdinfo / "6").write_text(
                "drm-driver: amdgpu\ndrm-client-id: 8\ndrm-pdev: 0000:11:00.0\ndrm-resident-vram: 4096 KiB\n",
                encoding="utf-8",
            )
            with mock.patch("src.launchers.runtime.linux.gpu_memory.SYSFS_DRM", root):
                rows = gpu_memory._fdinfo_process_vram(proc)
        self.assertEqual(rows, [{"pid": 321, "used_mb": 2.0, "adapter_id": "amdgpu"}])

    def test_gpu_process_usage_uses_fdinfo_when_amd_smi_is_missing(self):
        fallback = [{"pid": 5, "used_mb": 12.0, "adapter_id": "amdgpu"}]
        with (
            mock.patch("src.launchers.runtime.linux.gpu_memory._amd_smi_json", return_value=None),
            mock.patch("src.launchers.runtime.linux.gpu_memory._fdinfo_process_vram", return_value=fallback),
        ):
            self.assertEqual(gpu_memory.gpu_process_usage(), fallback)

    def test_rocm_snapshot_falls_back_to_sysfs_when_tools_are_missing(self):
        with (
            mock.patch("src.launchers.runtime.linux.gpu_memory._get_rocm_memory", return_value=None),
            mock.patch("src.launchers.runtime.linux.gpu_memory._sysfs_memory", return_value=(100.0, 16000.0, "card1")),
        ):
            snapshot = gpu_memory.rocm_snapshot()
        assert snapshot is not None
        self.assertEqual(snapshot.used_mb, 100.0)
        self.assertEqual(snapshot.total_mb, 16000.0)
        self.assertEqual(snapshot.adapter_id, "card1")

    def test_fast_counter_reads_sysfs_adapter_without_a_process(self):
        with (
            mock.patch("src.launchers.runtime.linux.gpu_memory._sysfs_memory", return_value=(100.0, 16000.0, "card1")),
            gpu_memory.adapter_counter() as counter,
        ):
            snapshot = gpu_memory.parse_adapter_counter(counter)
        assert snapshot is not None
        self.assertEqual(snapshot.used_mb, 100.0)
        self.assertEqual(snapshot.total_mb, 16000.0)
        self.assertIsNone(snapshot.process_used_mb)
        self.assertEqual(snapshot.adapter_id, "card1")

    def test_fast_counter_reads_fdinfo_for_the_target_process(self):
        with (
            mock.patch("src.launchers.runtime.linux.gpu_memory._sysfs_memory", return_value=(100.0, 16000.0, "card1")),
            mock.patch("src.launchers.runtime.linux.gpu_memory._card_pdev", return_value="0000:03:00.0"),
            mock.patch("src.launchers.runtime.linux.gpu_memory._fdinfo_pid_kib", return_value=512 * 1024),
            gpu_memory.adapter_counter() as counter,
        ):
            snapshot = gpu_memory.parse_process_counter(counter, 321)
        assert snapshot is not None
        self.assertEqual(snapshot.process_used_mb, 512.0)
        self.assertEqual(snapshot.used_mb, 100.0)

    def test_adapter_gpu_snapshot_uses_the_linux_sysfs_counter(self):
        with mock.patch("src.launchers.runtime.linux.gpu_memory._sysfs_memory", return_value=(100.0, 16000.0, "card1")):
            snapshot = gpu_memory.adapter_gpu_memory_snapshot()
        assert snapshot is not None
        self.assertEqual(snapshot.used_mb, 100.0)
        self.assertIsNone(snapshot.process_used_mb)

    def test_rocm_snapshot_sysfs_fallback_keeps_process_usage(self):
        with (
            mock.patch("src.launchers.runtime.linux.gpu_memory._get_rocm_memory", return_value=None),
            mock.patch("src.launchers.runtime.linux.gpu_memory._sysfs_memory", return_value=(100.0, 16000.0, "card1")),
            mock.patch("src.launchers.runtime.linux.gpu_memory._get_process_vram", return_value=42.5),
        ):
            snapshot = gpu_memory.rocm_snapshot(321)
        assert snapshot is not None
        self.assertEqual(snapshot.used_mb, 100.0)
        self.assertEqual(snapshot.total_mb, 16000.0)
        self.assertEqual(snapshot.process_used_mb, 42.5)
        self.assertEqual(snapshot.adapter_id, "card1")


if __name__ == "__main__":
    unittest.main()
