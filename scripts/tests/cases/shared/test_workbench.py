"""The workbench dashboard reads existing owners and refuses paths outside its roots."""

import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import requests

from scripts.launchers.workbench import api, server


class WorkbenchApiTests(unittest.TestCase):
    def test_models_report_install_and_active_order(self):
        with TemporaryDirectory() as folder:
            installed = Path(folder) / "active.gguf"
            installed.write_bytes(b"x" * 16)
            models = [
                SimpleNamespace(
                    label="z/active",
                    group="z",
                    category="llms",
                    path=installed,
                    in_use=True,
                    roles=("chat",),
                    filename="active.gguf",
                    notes="",
                ),
                SimpleNamespace(
                    label="a/missing",
                    group="a",
                    category="asr",
                    path=Path(folder) / "missing.gguf",
                    in_use=False,
                    roles=(),
                    filename="missing.gguf",
                    notes="",
                ),
            ]
            with patch.object(api.model_cfg, "MODELS", models):
                rows = api.model_rows()
        self.assertEqual([row["id"] for row in rows], ["z/active", "a/missing"])
        self.assertTrue(rows[0]["installed"])
        self.assertEqual(rows[0]["size_bytes"], 16)
        self.assertFalse(rows[1]["installed"])

    def test_recent_runs_reads_the_report_status(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "benchmarks"
            run = root / "case" / "unreviewed" / "1795578000000000000"
            artifacts = run / "artifacts"
            artifacts.mkdir(parents=True)
            (artifacts / "report.json").write_text(
                json.dumps({"name": "case", "status": "completed", "outcome": "unreviewed"}), encoding="utf-8"
            )
            with patch.object(api, "RUN_ROOTS", (root,)), patch.object(api.project_cfg, "BASE_DIR", base):
                rows = api.recent_runs()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "completed")
        self.assertEqual(rows[0]["area"], "case/unreviewed")

    def test_log_tail_is_bounded_to_allowlisted_roots(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "logs"
            root.mkdir()
            path = root / "one.log"
            path.write_text("first\nsecond\nthird\n", encoding="utf-8")
            with patch.object(api, "LOG_ROOTS", (root,)), patch.object(api.project_cfg, "BASE_DIR", base):
                text = api.log_tail("logs/one.log", 2)
                with self.assertRaises(ValueError):
                    api.log_tail("../outside.log")
        self.assertEqual(text, "second\nthird")

    def test_status_uses_the_existing_sections(self):
        with (
            patch.object(api, "service_rows", return_value=[]),
            patch.object(api, "model_rows", return_value=[{"id": "a", "installed": True, "in_use": True}]),
            patch.object(api, "recent_runs", return_value=[]),
            patch.object(api, "_gpu_row", return_value=None),
        ):
            payload = api.status()
        self.assertEqual(payload["models"], {"total": 1, "installed": 1, "active": 1})
        self.assertEqual(payload["services"], [])
        self.assertIn("workbench", payload)


class WorkbenchServerTests(unittest.TestCase):
    def test_asset_path_stays_inside_the_ui_folder(self):
        self.assertIsNotNone(server._asset_path("/"))
        self.assertIsNone(server._asset_path("/../api.py"))
        self.assertIsNone(server._asset_path("/missing.js"))

    def test_the_server_serves_the_shell_and_health_route(self):
        httpd = server.ExclusiveThreadingHTTPServer(("127.0.0.1", 0), server.WorkbenchHandler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{httpd.server_port}"
            page = requests.get(base + "/", timeout=2)
            health = requests.get(base + "/api/health", timeout=2)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
        self.assertEqual(page.status_code, 200)
        self.assertIn("AI Workbench", page.text)
        self.assertEqual(health.json(), {"ok": True})
