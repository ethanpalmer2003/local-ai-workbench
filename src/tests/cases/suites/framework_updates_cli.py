"""Framework npm/bun install and main entry behavior."""

import contextlib
import io
import json
import unittest
from pathlib import Path

from src.download.frameworks import framework_catalog as cfg
from src.download.frameworks import js_installs as npm_installer
from src.download.frameworks import update_frameworks as entry
from src.download.frameworks import update_shared as updater
from src.download.frameworks.shared import other_updates
from src.tests.shared.framework_update_fixtures import FakeResult, FakeRun
from src.tests.shared.paths import CasePaths


class FakeJsonResponse:
    def __init__(self, payload: dict[str, object]):
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, object]:
        return self.payload


class FrameworkUpdateCli(unittest.TestCase):
    pi_tool = next(tool for tool in cfg.TOOLS if tool.package == "@earendil-works/pi-coding-agent")

    def test_npm_check_only_reads_framework_manifest(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            manifest = root / "node_modules" / "@earendil-works" / "pi-coding-agent" / "package.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps({"version": "0.84.1"}), encoding="utf-8")
            run = FakeRun([])
            hooks = updater.UpdateHooks(
                http_get=lambda *_args, **_kwargs: FakeJsonResponse(
                    {"version": "1.0.0", "versions": {"1.0.0": {}}, "time": {"1.0.0": "2020-01-01T00:00:00Z"}}
                ),
                run=run,
            )
            with contextlib.redirect_stdout(io.StringIO()) as output:
                other_updates.process_js_package(self.pi_tool, root, check_only=True, hooks=hooks)
                self.assertEqual(run.calls, [])
                self.assertIn("UPDATE AVAILABLE", output.getvalue())
                self.assertEqual(json.loads(manifest.read_text(encoding="utf-8"))["version"], "0.84.1")

    def test_npm_update_uses_framework_prefix_and_exact_version(self):
        installed: list[tuple[Path, str]] = []
        hooks = updater.UpdateHooks(
            http_get=lambda *_args, **_kwargs: FakeJsonResponse(
                {"version": "1.0.0", "versions": {"1.0.0": {}}, "time": {"1.0.0": "2020-01-01T00:00:00Z"}}
            ),
            install_package=lambda dest, spec: installed.append((dest, spec)),
        )
        with CasePaths(__file__).temporary_directory() as folder:
            destination = Path(folder) / "npm-test-prefix"
            with contextlib.redirect_stdout(io.StringIO()) as output:
                other_updates.process_js_package(self.pi_tool, destination, check_only=False, hooks=hooks)
            self.assertEqual(installed, [(destination, "@earendil-works/pi-coding-agent@1.0.0")])
            self.assertIn("UPDATING @earendil-works/pi-coding-agent (NOT INSTALLED -> 1.0.0)", output.getvalue())
            self.assertIn("UPDATED @earendil-works/pi-coding-agent -> 1.0.0", output.getvalue())

    def test_bun_install_success_skips_the_npm_fallback(self):
        with CasePaths(__file__).temporary_directory() as folder:
            destination = Path(folder) / "bun-prefix"
            run = FakeRun([FakeResult(returncode=0)])
            hooks = npm_installer.JsInstallHooks(bun_exe=lambda: "bun", run=run)
            npm_installer.install_exact(destination, "some-package@1.0.0", hooks=hooks)
            self.assertEqual(len(run.calls), 1)
            self.assertEqual(run.calls[0][0][:3], ["bun", "add", "--cwd"])

    def test_bun_failure_falls_back_to_npm_and_says_why(self):
        with CasePaths(__file__).temporary_directory() as folder:
            destination = Path(folder) / "bun-fallback-prefix"
            run = FakeRun([FakeResult(returncode=1), FakeResult(returncode=0)])
            hooks = npm_installer.JsInstallHooks(bun_exe=lambda: "bun", run=run, npm_prefix=lambda: ["npm"])
            with contextlib.redirect_stdout(io.StringIO()) as output:
                npm_installer.install_exact(destination, "some-package@1.0.0", hooks=hooks)
            self.assertEqual(len(run.calls), 2)
            command = run.calls[1][0]
            self.assertEqual(command[:3], ["npm", "install", "--prefix"])
            self.assertEqual(command[-1], "some-package@1.0.0")
            self.assertIn("Falling back to npm", output.getvalue())

    def _update_runtime(self, folder: str, process) -> entry.UpdateRuntime:
        return entry.UpdateRuntime(
            process_tool=process,
            toolchain_check=lambda: [],
            toolchain_apply=lambda _rows: False,
            prerequisite_check=lambda: [],
            cache_dir=Path(folder),
            logs_dir=Path(folder),
        )

    def test_main_check_only_does_not_install(self):
        calls: list[tuple[str, bool]] = []

        def process(tool: cfg.ToolSpec, _folder: Path, check_only: bool, summary=None):
            calls.append((tool.name, check_only))
            return True

        with CasePaths(__file__).temporary_directory() as folder, contextlib.redirect_stdout(io.StringIO()):
            entry.main(["--check-only", "--skip-comfyui"], runtime=self._update_runtime(folder, process))
        active = [tool for tool in cfg.TOOLS if tool.in_use]
        expected = sum(tool.name != "comfyui/rocm" for tool in active)
        self.assertEqual(len(calls), expected)
        self.assertTrue(all(check_only for _name, check_only in calls))

    def test_defaults_selects_only_default_stack_without_comfyui(self):
        calls: list[str] = []

        def process(tool: cfg.ToolSpec, _folder: Path, _check_only: bool, summary=None):
            calls.append(tool.name)
            return True

        with CasePaths(__file__).temporary_directory() as folder, contextlib.redirect_stdout(io.StringIO()):
            result = entry.main(["--check-only", "--defaults"], runtime=self._update_runtime(folder, process))
            self.assertEqual(result, 0)
        self.assertEqual(set(calls), set(cfg.default_tool_names()))
        self.assertIn("polystrata", calls)
        self.assertIn("koboldcpp", calls)
        self.assertIn("sdcpp/rocm", calls)
        self.assertIn("speech/both/audiocpp/vulkan", calls)
        self.assertNotIn("speech/asr/whispercpp/vulkan-build", calls)
        self.assertNotIn("coding_agent/pi", calls)
        self.assertNotIn("llamacpp/additions/sccache", calls)
        self.assertNotIn("llamacpp/additions/llama-cpp-rdna-boosts", calls)
        self.assertIn("comfyui/rocm", cfg.default_tool_names("windows"))
        self.assertNotIn("comfyui/rocm", cfg.default_tool_names())

    def test_main_reports_failed_update_and_still_checks_remaining_tools(self):
        calls: list[str] = []
        total = sum(tool.in_use for tool in cfg.TOOLS)

        def process(tool: cfg.ToolSpec, _folder: Path, _check_only: bool, summary=None):
            calls.append(tool.name)
            return len(calls) != 1

        with CasePaths(__file__).temporary_directory() as folder, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(entry.main(["--check-only"], runtime=self._update_runtime(folder, process)), 1)
        self.assertEqual(len(calls), total)
