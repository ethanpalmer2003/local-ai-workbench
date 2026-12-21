"""Toolchain checks: version parsing, npm/uv/pip status and update dispatch."""

import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts.download.frameworks import toolchains


def _tool(name: str = "demo", latest: str = "2.0.0") -> toolchains.Toolchain:
    return toolchains.Toolchain(name, ["demo", "--version"], lambda: latest, ["demo", "update"])


class ToolchainTests(unittest.TestCase):
    def test_version_parsing(self) -> None:
        self.assertEqual(toolchains._version("npm 10.9.2"), (10, 9, 2))
        self.assertEqual(toolchains._version("pip 25.2 (python 3.13)"), (25, 2, 0))
        self.assertIsNone(toolchains._version("no version"))

    def test_a_missing_executable_is_reported(self) -> None:
        rows = toolchains.check(tools=[_tool()], which=lambda _name: None)
        self.assertEqual(rows[0].status, "missing")

    def test_a_behind_tool_is_available_and_a_current_one_is_not(self) -> None:
        behind = _tool("behind", latest="2.0.0")
        current = _tool("current", latest="1.0.0")
        rows = toolchains.check(
            tools=[behind, current], which=lambda _name: "C:/bin/demo.exe", run=lambda _command: (0, "demo 1.0.0")
        )
        self.assertEqual([row.status for row in rows], ["available", "current"])
        self.assertEqual(rows[0].latest, "2.0.0")

    def test_apply_updates_only_available_rows(self) -> None:
        behind = _tool("behind")
        current = _tool("current", latest="1.0.0")
        rows = [
            toolchains.Row("behind", "1.0.0", "2.0.0", "available"),
            toolchains.Row("current", "1.0.0", "1.0.0", "current"),
        ]
        calls: list[list[str]] = []

        def fake_run(command: list[str]) -> tuple[int, str]:
            calls.append(command)
            return 0, "updated"

        self.assertFalse(toolchains.apply(rows, tools=[behind, current], run=fake_run))
        self.assertEqual(calls, [["demo", "update"]])

    def test_a_failed_toolchain_update_is_reported(self) -> None:
        rows = [toolchains.Row("behind", "1.0.0", "2.0.0", "available")]
        self.assertTrue(toolchains.apply(rows, tools=[_tool("behind")], run=lambda _command: (1, "denied")))

    def test_apply_runs_a_callable_update(self) -> None:
        tool = toolchains.Toolchain("behind", ["demo", "--version"], lambda: "2.0.0", lambda: (0, "updated"))
        rows = [toolchains.Row("behind", "1.0.0", "2.0.0", "available")]
        self.assertFalse(toolchains.apply(rows, tools=[tool], run=lambda _command: (1, "unused")))

    def test_uv_archive_extracts_the_binary(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "uv.zip"
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("uv-x86_64-pc-windows-msvc/uv.exe", "binary")
            binary = toolchains._extract_uv(archive, root / "out")
        self.assertEqual(binary.name, "uv.exe")

    def test_replacing_uv_checks_version_before_move(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "new" / "uv.exe"
            source.parent.mkdir()
            source.write_text("new", encoding="utf-8")
            target = root / "bin" / "uv.exe"
            code, output = toolchains._replace_uv(source, target, run=lambda _command: (0, "uv 0.14.0"))
            self.assertEqual(code, 0)
            self.assertEqual(output, "uv 0.14.0")
            self.assertEqual(target.read_text(encoding="utf-8"), "new")
            self.assertFalse(source.exists())
