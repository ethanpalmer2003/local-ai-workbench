"""External asset audit names user-profile harness paths and running programs outside the workspace."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts.review.audit.windows import external_assets


class ExternalAssetTests(unittest.TestCase):
    def test_specs_cover_harness_state_store_apps_and_dependencies(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            app = root / "AppData" / "Roaming" / "Command Code"
            app.mkdir(parents=True)
            (root / ".commandcode").mkdir()
            store_app = root / "ProgramFiles" / "WindowsApps" / "OpenAI.Codex_26.1_x64__abc"
            store_app.mkdir(parents=True)
            tool = root / "vendor" / "node.exe"
            tool.parent.mkdir()
            tool.write_bytes(b"x")
            specs = external_assets._specs(
                home=root,
                base=root / "repo",
                which=lambda name: str(tool) if name == "node" else None,
                program_files=root / "ProgramFiles",
            )
        paths = {spec.path: spec for spec in specs}
        self.assertIn(app, paths)
        self.assertIn(root / ".commandcode", paths)
        self.assertIn(store_app, paths)
        self.assertEqual(paths[tool].kind, "dependency")
        self.assertEqual(paths[root / "AppData" / "Local" / "uv" / "cache"].kind, "runtime")

    def test_rows_measure_files_and_mark_running_assets(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            app = root / "app"
            (app / "bin").mkdir(parents=True)
            (app / "bin" / "commandcode.exe").write_bytes(b"exe")
            (app / "data.txt").write_bytes(b"12345")
            specs = [
                external_assets.AssetSpec("app", "Command Code", app),
                external_assets.AssetSpec("state", "Missing", root / "missing"),
            ]
            process = external_assets.ProcessRow(
                7, "commandcode-desktop.exe", str(app / "bin" / "commandcode.exe"), str(app / "bin" / "commandcode.exe")
            )
            rows = external_assets._rows(specs, [process])
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.files, 2)
        self.assertEqual(row.size_bytes, 8)
        self.assertEqual(row.size, "8 B")
        self.assertTrue(row.running)

    def test_measure_reports_the_newest_file_time(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "tree"
            root.mkdir()
            old = root / "old.txt"
            new = root / "new.txt"
            old.write_bytes(b"a")
            new.write_bytes(b"bb")
            os.utime(old, (1000, 1000))
            os.utime(new, (2000, 2000))
            files, size_bytes, newest = external_assets._measure(root, sizes=True)
        self.assertEqual((files, size_bytes, int(newest)), (2, 3, 2000))

    def test_outside_processes_keep_only_external_executables(self) -> None:
        base = Path("C:/AI")
        processes = [
            external_assets.ProcessRow(
                1, "commandcode-cli.exe", "C:/AI/runs/framework-state/coding_agent/commandcode/commandcode-cli.exe"
            ),
            external_assets.ProcessRow(2, "commandcode-desktop.exe", "D:/Command Code/commandcode-desktop.exe"),
            external_assets.ProcessRow(3, "codex-windows-sandbox-service.exe", ""),
        ]
        outside = external_assets._outside_processes(processes, base)
        self.assertEqual([process.name for process in outside], ["commandcode-desktop.exe"])

    def test_harness_process_names_exclude_unrelated_programs(self) -> None:
        self.assertTrue(external_assets._matches_harness("Command Code.exe"))
        self.assertTrue(external_assets._matches_harness("commandcode-desktop.exe"))
        self.assertTrue(external_assets._matches_harness("codex-windows-sandbox-service.exe"))
        self.assertTrue(external_assets._matches_harness("pi.exe"))
        self.assertFalse(external_assets._matches_harness("notepad.exe"))

    def test_main_prints_assets_and_outside_processes(self) -> None:
        row = external_assets.AssetRow("app", "Command Code", "D:/Command Code", 1, "3 B", 3, "2026-01-02 03:04", True)
        process = external_assets.ProcessRow(4, "commandcode-desktop.exe", "D:/Command Code/commandcode-desktop.exe")
        output = io.StringIO()
        with (
            patch("scripts.review.audit.windows.external_assets._specs", return_value=[]),
            patch("scripts.review.audit.windows.external_assets._processes", return_value=[process]),
            patch("scripts.review.audit.windows.external_assets._rows", return_value=[row]),
            redirect_stdout(output),
        ):
            status = external_assets.main([])
        self.assertEqual(status, 0)
        self.assertIn("Command Code", output.getvalue())
        self.assertIn("commandcode-desktop.exe", output.getvalue())
        self.assertIn("external_assets=1", output.getvalue())

    def test_main_json_lists_assets_and_outside_processes(self) -> None:
        row = external_assets.AssetRow("app", "Command Code", "X", 1, "3 B", 3, "2026-01-02 03:04", False)
        process = external_assets.ProcessRow(4, "commandcode-desktop.exe", "X")
        output = io.StringIO()
        with (
            patch("scripts.review.audit.windows.external_assets._specs", return_value=[]),
            patch("scripts.review.audit.windows.external_assets._processes", return_value=[process]),
            patch("scripts.review.audit.windows.external_assets._rows", return_value=[row]),
            redirect_stdout(output),
        ):
            status = external_assets.main(["--json"])
        payload = json.loads(output.getvalue())
        self.assertEqual(status, 0)
        self.assertEqual(payload["assets"][0]["purpose"], "Command Code")
        self.assertEqual(payload["outside_processes"][0]["name"], "commandcode-desktop.exe")


if __name__ == "__main__":
    unittest.main()
