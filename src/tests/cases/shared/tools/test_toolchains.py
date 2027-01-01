"""Toolchain checks: version parsing, npm/uv/pip status and update dispatch."""

import tempfile
import unittest
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.config import project_config as project_cfg
from src.config.shared.adoption import COOLDOWN_DAYS, aged_npm_version, aged_pypi_version, exclude_newer_days
from src.download.frameworks import toolchains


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
        executable = project_cfg.exe_name("uv")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "uv.zip"
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr(f"uv-x86_64-pc-windows-msvc/{executable}", "binary")
            binary = toolchains._extract_uv(archive, root / "out")
        self.assertEqual(binary.name, executable)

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


def _stamp(days: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).isoformat()


class AgedAdoptionTests(unittest.TestCase):
    def test_pypi_chooses_the_newest_release_outside_the_window(self) -> None:
        payload = {
            "releases": {
                "1.0.0": [{"upload_time_iso_8601": _stamp(30)}],
                "1.1.0": [{"upload_time_iso_8601": _stamp(10)}],
                "1.2.0": [{"upload_time_iso_8601": _stamp(1)}],
            }
        }
        self.assertEqual(aged_pypi_version(payload, COOLDOWN_DAYS), "1.1.0")
        self.assertIsNone(aged_pypi_version({"releases": {"1.2.0": payload["releases"]["1.2.0"]}}))

    def test_npm_chooses_the_newest_release_outside_the_window(self) -> None:
        payload = {
            "versions": {"1.0.0": {}, "1.1.0": {}, "1.2.0": {}},
            "time": {"1.0.0": _stamp(30), "1.1.0": _stamp(10), "1.2.0": _stamp(1)},
        }
        self.assertEqual(aged_npm_version(payload, COOLDOWN_DAYS), "1.1.0")
        self.assertIsNone(aged_npm_version({"versions": {"1.2.0": {}}, "time": {"1.2.0": _stamp(1)}}))

    def test_exclude_newer_spelling_comes_from_the_shared_window(self) -> None:
        self.assertEqual(exclude_newer_days(), f"{COOLDOWN_DAYS} days")

    def test_targeted_update_receives_the_aged_latest_version(self) -> None:
        seen: list[str] = []
        tool = toolchains.Toolchain(
            "behind", ["demo", "--version"], lambda: "2.0.0", [], lambda version: (seen.append(version) or 0, "updated")
        )
        rows = [toolchains.Row("behind", "1.0.0", "2.0.0", "available")]
        self.assertFalse(toolchains.apply(rows, tools=[tool], run=lambda _command: (1, "unused")))
        self.assertEqual(seen, ["2.0.0"])

    def test_a_delayed_bun_latest_shows_current_without_offering_a_fresh_release(self) -> None:
        tool = toolchains.Toolchain("bun", ["bun", "--version"], lambda: "", ["bun", "upgrade"])
        rows = toolchains.check(tools=[tool], which=lambda _name: "C:/bin/bun.exe", run=lambda _command: (0, "1.5.0"))
        self.assertEqual(rows[0].status, "current")
