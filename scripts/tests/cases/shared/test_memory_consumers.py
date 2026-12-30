"""Memory consumer rows label Workbench services, model processes and external consumers."""

import unittest
from types import SimpleNamespace

from scripts.launchers.runtime import memory_consumers
from scripts.shared.platform.gpu_memory_types import GpuMemorySnapshot


def _process(pid: int, name: str, rss: int, command: list[str]) -> SimpleNamespace:
    return SimpleNamespace(info={"pid": pid, "name": name, "memory_info": SimpleNamespace(rss=rss), "cmdline": command})


class MemoryConsumerTests(unittest.TestCase):
    def test_usage_labels_workbench_and_external_consumers(self):
        processes = [
            _process(10, "python.exe", 300, ["scripts.launchers.workbench"]),
            _process(20, "llama-server.exe", 200, ["llama-server", "-m", "model.gguf"]),
            _process(30, "browser.exe", 900, ["browser.exe"]),
        ]
        payload = memory_consumers.usage(
            roles={20: "LLM model"},
            workbench_pid=10,
            process_iter=lambda _attrs: processes,
            vram_rows=lambda: [{"pid": 20, "used_mb": 512.0, "adapter_id": "gpu0"}],
            adapter_snapshot=lambda: GpuMemorySnapshot(1024.0, 4096.0, 512.0, adapter_id="gpu0"),
            ram_provider=lambda: {"total_bytes": 1000, "used_bytes": 600, "available_bytes": 400},
        )
        rows = {row["pid"]: row for row in payload["processes"]}
        self.assertEqual(rows[10]["scope"], "Workbench")
        self.assertEqual(rows[10]["role"], "Workbench server")
        self.assertEqual(rows[20]["scope"], "Workbench")
        self.assertEqual(rows[20]["role"], "LLM model")
        self.assertEqual(rows[20]["vram_mb"], 512.0)
        self.assertEqual(rows[30]["scope"], "Other")
        self.assertEqual(rows[30]["role"], "External process")
        self.assertEqual(payload["vram"]["total_mb"], 4096.0)
        self.assertEqual(payload["ram"]["used_bytes"], 600)

    def test_inferred_model_processes_are_workbench_scoped(self):
        processes = [_process(22, "llama-server.exe", 100, ["llama-server", "-m", "model.gguf"])]
        payload = memory_consumers.usage(
            process_iter=lambda _attrs: processes,
            vram_rows=lambda: [],
            adapter_snapshot=lambda: None,
            ram_provider=lambda: None,
        )
        row = payload["processes"][0]
        self.assertEqual(row["scope"], "Workbench")
        self.assertEqual(row["role"], "llama.cpp model")
        self.assertIsNone(payload["vram"]["used_mb"])
        self.assertIsNone(payload["ram"])

    def test_gpu_sampler_failure_keeps_ram_consumers(self):
        processes = [_process(40, "other.exe", 700, ["other.exe"])]

        def failing_vram_rows():
            raise RuntimeError("no gpu")

        payload = memory_consumers.usage(
            process_iter=lambda _attrs: processes,
            vram_rows=failing_vram_rows,
            adapter_snapshot=lambda: None,
            ram_provider=lambda: {"total_bytes": 1000, "used_bytes": 700, "available_bytes": 300},
        )
        self.assertEqual(payload["processes"][0]["pid"], 40)
        self.assertIsNone(payload["processes"][0]["vram_mb"])
