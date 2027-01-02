"""Memory consumer rows label Workbench services, model processes and external consumers."""

import unittest
from types import SimpleNamespace
from typing import Any, cast

from src.config import project_config as project_cfg
from src.launchers.coding_agent import pi_web
from src.launchers.runtime import memory_consumers
from src.shared.platform.gpu_memory_types import GpuMemorySnapshot


def _process(pid: int, name: str, rss: int, command: list[str]) -> SimpleNamespace:
    return SimpleNamespace(info={"pid": pid, "name": name, "memory_info": SimpleNamespace(rss=rss), "cmdline": command})


def _usage(**kwargs: Any) -> dict[str, Any]:
    return cast(dict[str, Any], memory_consumers.usage(**kwargs))


class MemoryConsumerTests(unittest.TestCase):
    def test_usage_labels_workbench_and_external_consumers(self):
        processes = [
            _process(10, "python.exe", 300, ["src.launchers.workbench"]),
            _process(20, "llama-server.exe", 200, ["llama-server", "-m", "model.gguf"]),
            _process(30, "browser.exe", 900, ["browser.exe"]),
        ]
        payload = _usage(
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
        self.assertEqual(rows[30]["role"], "External")
        self.assertEqual(payload["vram"]["total_mb"], 4096.0)
        self.assertEqual(payload["ram"]["used_bytes"], 600)

    def test_usage_reports_igpu_total_usage(self):
        payload = _usage(
            process_iter=lambda _attrs: [],
            vram_rows=lambda: [],
            adapter_snapshot=lambda: None,
            igpu_snapshot=lambda: GpuMemorySnapshot(384.0, 512.0, None, adapter_id="card0"),
            ram_provider=lambda: None,
        )
        self.assertEqual(
            payload["igpu"], {"used_mb": 384.0, "total_mb": 512.0, "available_mb": 128.0, "adapter_id": "card0"}
        )

    def test_unattributed_vram_makes_scope_totals_match_the_adapter(self):
        processes = [_process(30, "browser.exe", 900, ["browser.exe"])]
        payload = _usage(
            process_iter=lambda _attrs: processes,
            vram_rows=lambda: [{"pid": 30, "used_mb": 500.0, "adapter_id": "gpu0"}],
            adapter_snapshot=lambda: GpuMemorySnapshot(800.0, 4096.0, None, adapter_id="gpu0"),
            ram_provider=lambda: None,
        )
        rows = payload["processes"]
        residual = next(row for row in rows if row["name"] == "Unattributed VRAM")
        self.assertEqual(residual["scope"], "Other")
        self.assertEqual(residual["role"], "External")
        self.assertEqual(residual["vram_mb"], 300.0)
        self.assertEqual(sum(row["vram_mb"] or 0.0 for row in rows), payload["vram"]["used_mb"])

    def test_inferred_model_processes_are_workbench_scoped(self):
        processes = [_process(22, "llama-server.exe", 100, ["llama-server", "-m", "model.gguf"])]
        payload = _usage(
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

    def test_harness_processes_are_workbench_scoped(self):
        freehand = project_cfg.component("coding_agent/freehand").framework_dir / "desktop" / "Freehand.exe"
        pi_cli = project_cfg.component("coding_agent/pi").framework_dir / "node_modules" / "pi" / "cli.js"
        oppi = project_cfg.component("coding_agent/oppi").framework_dir / "extension" / "oppi.ts"
        codex = project_cfg.component("coding_agent/codex").framework_dir / "codex.exe"
        processes = [
            _process(50, "Freehand.exe", 400, [str(freehand)]),
            _process(51, "bun.exe", 300, pi_web.command("index.js")),
            _process(52, "codex.exe", 200, [str(codex)]),
            _process(53, "bun.exe", 150, ["bun", str(pi_cli)]),
            _process(54, "bun.exe", 100, ["bun", str(pi_cli), "--extension", str(oppi)]),
        ]
        payload = _usage(
            process_iter=lambda _attrs: processes,
            vram_rows=lambda: [],
            adapter_snapshot=lambda: None,
            ram_provider=lambda: None,
        )
        rows = {row["pid"]: row for row in payload["processes"]}
        self.assertEqual(rows[50]["role"], "FreeHand harness")
        self.assertEqual(rows[51]["role"], "Harness web")
        self.assertEqual(rows[52]["role"], "Codex harness")
        self.assertEqual(rows[53]["role"], "Pi harness")
        self.assertEqual(rows[54]["role"], "Oppi harness")
        for pid in (50, 51, 52, 53, 54):
            self.assertEqual(rows[pid]["scope"], "Workbench")

    def test_gpu_sampler_failure_keeps_ram_consumers(self):
        processes = [_process(40, "other.exe", 700, ["other.exe"])]

        def failing_vram_rows():
            raise RuntimeError("no gpu")

        payload = _usage(
            process_iter=lambda _attrs: processes,
            vram_rows=failing_vram_rows,
            adapter_snapshot=lambda: None,
            ram_provider=lambda: {"total_bytes": 1000, "used_bytes": 700, "available_bytes": 300},
        )
        self.assertEqual(payload["processes"][0]["pid"], 40)
        self.assertIsNone(payload["processes"][0]["vram_mb"])
