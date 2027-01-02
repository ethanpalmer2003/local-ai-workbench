"""Build targets: which entries compile, how a build starts, and the records that describe them."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.config import project_config as project_cfg
from src.config.coding_agent import clients as agent_settings
from src.download.frameworks import build_frameworks as build_all
from src.download.frameworks.coding_agent.freehand import build as freehand_build
from src.download.frameworks.speech.asr import whispercpp as whisper_build
from src.download.frameworks.speech.asr.linux import toolchain as linux_toolchain
from src.shared.platform import api as platform_api
from src.tests.shared.paths import CasePaths


class FrameworkBuilds(unittest.TestCase):
    def test_build_command_targets_are_the_sources_compiled_by_hand(self):
        targets = build_all._targets()
        self.assertEqual([target.name for target in targets], ["avalon", "hrx", "rdna", "whisper", "freehand"])
        self.assertEqual(targets[0].build_command[:2], ("cmake", "--build"))
        self.assertIn("src.download.frameworks.speech.asr.whispercpp", targets[3].build_command)
        self.assertIn("src.download.frameworks.coding_agent.freehand.build", targets[4].build_command)

    def test_a_plain_build_skips_the_deferred_arms(self):
        """a deferred build still runs when it is named."""
        self.assertEqual(
            [target.name for target in build_all._buildable(build_all._targets())], ["avalon", "rdna", "whisper"]
        )
        self.assertEqual([target.name for target in build_all._targets(["hrx"])], ["hrx"])

    def test_the_whisper_build_compiles_the_newest_checkout_without_checking_upstream(self):
        calls: list[str] = []

        def builder(tool, _destination, _temporary):
            calls.append(tool.name)

        self.assertEqual(whisper_build.main(["--build"], builder=builder), 0)
        self.assertEqual(calls, [whisper_build.build_tool().name])

    def test_the_newest_whisper_checkout_is_the_one_built(self):
        tool = whisper_build.build_tool()
        with CasePaths(__file__).temporary_directory() as folder:
            additions = Path(folder)
            older = additions / "source-b100"
            newer = additions / "source-b200"
            older.mkdir()
            newer.mkdir()
            os.utime(older, (1_000_000, 1_000_000))
            os.utime(newer, (1_000_100, 1_000_100))
            self.assertEqual(whisper_build.newest_checkout(tool, additions), newer)

    def test_old_whisper_build_trees_are_retired_after_the_new_install(self):
        tool = whisper_build.build_tool()
        with CasePaths(__file__).temporary_directory() as folder:
            additions = Path(folder) / "additions"
            archive = Path(folder) / "archive"
            additions.mkdir()
            archive.mkdir()
            for name in ("source-b100", "build-b100-vulkan", "source-b200", "build-b200-vulkan"):
                (additions / name).mkdir()
            (additions / "unrelated.txt").write_text("keep", encoding="utf-8")
            saved: list[str] = []

            def move(path: Path, _root: Path, _reason: str) -> Path:
                target = archive / path.name
                path.rename(target)
                saved.append(path.name)
                return target

            retired = whisper_build._retire_old_build_trees(tool, "b200", additions=additions, archive=move)
            self.assertEqual([path.name for path in retired], ["build-b100-vulkan", "source-b100"])
            self.assertEqual(saved, ["build-b100-vulkan", "source-b100"])
            self.assertTrue((additions / "source-b200").is_dir())
            self.assertTrue((additions / "build-b200-vulkan").is_dir())
            self.assertTrue((additions / "unrelated.txt").is_file())
            self.assertFalse((additions / "source-b100").exists())
            self.assertFalse((additions / "build-b100-vulkan").exists())

    def test_the_whisper_linux_toolchain_takes_the_sdk_from_the_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            sdk = Path(folder)
            (sdk / "bin").mkdir()
            (sdk / "lib" / "VulkanLoader" / "lib").mkdir(parents=True)
            (sdk / "bin" / project_cfg.exe_name("glslc")).write_text("", encoding="utf-8")
            (sdk / "lib" / "VulkanLoader" / "lib" / "libvulkan.so").write_text("", encoding="utf-8")
            tools = Path(folder) / "tools"
            tools.mkdir()
            cmake = tools / project_cfg.exe_name("cmake")
            ninja = tools / project_cfg.exe_name("ninja")
            cmake.write_text("", encoding="utf-8")
            ninja.write_text("", encoding="utf-8")
            cmake.chmod(0o755)
            ninja.chmod(0o755)
            isolated_tools = Path(folder) / "workspace-tools"
            with patch.dict(os.environ, {"VULKAN_SDK": str(sdk), "PATH": str(tools)}):
                env, found_cmake, found_ninja, found = linux_toolchain.toolchain(tool_bin_dir=isolated_tools)
            self.assertEqual(found, sdk)
            self.assertEqual(env["VULKAN_SDK"], str(sdk))
            self.assertEqual(
                (os.path.normcase(found_cmake), os.path.normcase(found_ninja)),
                (os.path.normcase(str(cmake)), os.path.normcase(str(ninja))),
            )

    def test_freehand_build_runs_the_desktop_bundle_scripts(self):
        client = agent_settings.FREEHAND_CLIENT
        executable = client.exe.relative_to(client.framework_dir)
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "pyproject.toml").write_text("", encoding="utf-8")
            desktop = root / "desktop"
            desktop.mkdir()
            (desktop / "package.json").write_text("{}", encoding="utf-8")
            built = root / executable
            built.parent.mkdir(parents=True)
            built.write_bytes(b"exe")
            tools = root / "tools"
            tools.mkdir()
            for name in ("uv", "bun"):
                tool = tools / name
                tool.write_bytes(b"")
                tool.chmod(0o755)
                if platform_api.EXECUTABLE_SUFFIX:
                    (tools / f"{name}.exe").write_bytes(b"")
            old_path = os.environ.get("PATH")
            os.environ["PATH"] = str(tools) + os.pathsep + (old_path or "")
            calls: list[tuple[list[str], Path]] = []

            def runner(command: list[str], *, cwd: Path, **_kwargs: object) -> subprocess.CompletedProcess[str]:
                calls.append((command, cwd))
                return subprocess.CompletedProcess(command, 0, "", "")

            try:
                self.assertEqual(freehand_build._build(root, runner=runner), built)
            finally:
                if old_path is None:
                    os.environ.pop("PATH", None)
                else:
                    os.environ["PATH"] = old_path
            uv = str(tools / ("uv.exe" if platform_api.EXECUTABLE_SUFFIX else "uv"))
            bun = str(tools / ("bun.exe" if platform_api.EXECUTABLE_SUFFIX else "bun"))
            self.assertEqual(
                [command for command, _cwd in calls],
                [
                    [uv, "sync", "--locked", "--python", "3.12"],
                    [bun, "install"],
                    [bun, "scripts/bundle-cli.js"],
                    [bun, "scripts/dev-app.js"],
                ],
            )
            self.assertEqual([cwd for _command, cwd in calls], [root, desktop, desktop, desktop])

    def test_a_build_target_may_name_its_own_commit(self):
        target = build_all.BuildTarget(
            "fixture", "Fixture", (), Path("binary.exe"), ("true",), Path("."), commit=lambda: "abc"
        )
        self.assertEqual(build_all._source_commit(target), "abc")


class BuildStatusTests(unittest.TestCase):
    def target(self, root: Path) -> build_all.BuildTarget:
        return build_all.BuildTarget("fixture", "Fixture", (root,), root / "binary.exe", ("true",), root)

    def test_build_status_distinguishes_missing_stale_and_current(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            state = root / "builds.json"
            target = build_all.BuildTarget(
                "fixture", "Fixture", (root,), root / "binary.exe", ("true",), root, commit=lambda: "abc"
            )
            self.assertEqual(build_all._status(target, state)[0], "missing")
            target.binary.write_bytes(b"exe")
            self.assertEqual(build_all._status(target, state)[0], "no record")
            build_all._record(target, "old", 1.0, state)
            self.assertEqual(build_all._status(target, state)[0], "stale")
            build_all._record(target, "abc", 1.0, state)
            self.assertEqual(build_all._status(target, state)[0], "current")

    def test_a_build_that_clones_its_source_is_not_refused(self):
        """the Windows SDK bin rides PATH so lld-link finds mt.exe for the manifest."""
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            commits = [None, "abc"]
            target = build_all.BuildTarget(
                "fixture",
                "Fixture",
                (root,),
                root / "binary.exe",
                ("true",),
                root,
                commit=lambda: commits.pop(0),
                clones_source=True,
            )
            calls: list[tuple[list[str], dict[str, object]]] = []
            state = root / "builds.json"

            def runner(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
                calls.append((command, kwargs))
                return subprocess.CompletedProcess(command, 0, "", "")

            self.assertEqual(build_all._run_builds([target], state_path=state, runner=runner), 0)
            self.assertEqual(len(calls), 1)
            saved = json.loads(state.read_text(encoding="utf-8"))
            self.assertEqual(saved["fixture"]["source_commit"], "abc")
            bin_dir = platform_api.build_tool_bin_dir()
            if bin_dir is not None:
                environment = calls[0][1]["env"]
                assert isinstance(environment, dict)
                self.assertTrue(environment["PATH"].startswith(str(bin_dir)))

    def test_latest_appends_the_flag_only_to_latest_flag_targets(self):
        """--latest reaches fetching builds. checkouts built as-is keep their plain command."""
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            fetching = build_all.BuildTarget(
                "fetching",
                "Fetching",
                (root,),
                root / "binary.exe",
                ("true",),
                root,
                commit=lambda: "abc",
                latest_flag=True,
            )
            plain = build_all.BuildTarget(
                "plain", "Plain", (root,), root / "binary.exe", ("true",), root, commit=lambda: "abc"
            )
            calls: list[list[str]] = []

            def runner(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
                calls.append(command)
                return subprocess.CompletedProcess(command, 0, "", "")

            state = root / "builds.json"
            self.assertEqual(build_all._run_builds([fetching, plain], state_path=state, runner=runner, latest=True), 0)
            self.assertEqual(calls, [["true", "--latest"], ["true"]])

    def test_a_build_without_source_or_clone_is_refused(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            target = build_all.BuildTarget(
                "fixture", "Fixture", (root,), root / "binary.exe", ("true",), root, commit=lambda: None
            )
            state = root / "builds.json"

            def runner(_command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
                raise AssertionError("a build without a source must not run")

            self.assertEqual(build_all._run_builds([target], state_path=state, runner=runner), 1)
            self.assertFalse(state.exists())

    def test_a_missing_source_is_not_a_build(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            target = build_all.BuildTarget(
                "fixture", "Fixture", (root,), root / "binary.exe", ("true",), root, commit=lambda: None
            )
            self.assertEqual(build_all._status(target), ("source missing", None, None))
