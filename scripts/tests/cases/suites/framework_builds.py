"""Build targets: which entries compile, how a build starts, and the records that describe them."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.download.frameworks import build_frameworks as build_all
from scripts.download.frameworks.asr import whispercpp as whisper_build
from scripts.download.frameworks.asr.linux import toolchain as linux_toolchain
from scripts.shared.platform import api as platform_api
from scripts.tests.shared.paths import CasePaths


class FrameworkBuilds(unittest.TestCase):
    def test_build_command_targets_are_the_sources_compiled_by_hand(self):
        targets = build_all.targets()
        self.assertEqual([target.name for target in targets], ["avalon", "hrx", "rdna", "whisper"])
        self.assertEqual(targets[0].build_command[:2], ("cmake", "--build"))
        self.assertIn("scripts.download.frameworks.asr.whispercpp", targets[3].build_command)

    def test_a_plain_build_skips_the_deferred_arms(self):
        """a deferred build still runs when it is named."""
        self.assertEqual(
            [target.name for target in build_all.buildable(build_all.targets())], ["avalon", "rdna", "whisper"]
        )
        self.assertEqual([target.name for target in build_all.targets(["hrx"])], ["hrx"])

    def test_the_whisper_build_compiles_the_newest_checkout_without_checking_upstream(self):
        with (
            patch.object(whisper_build, "build_checkout") as build,
            patch.object(whisper_build, "latest_source_tag") as upstream,
        ):
            self.assertEqual(whisper_build.main(["--build"]), 0)
        build.assert_called_once()
        upstream.assert_not_called()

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
            with patch.object(whisper_build.project_cfg, "framework_install_dir", return_value=additions):
                self.assertEqual(whisper_build.newest_checkout(tool), newer)

    def test_the_whisper_linux_toolchain_takes_the_sdk_from_the_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            sdk = Path(folder)
            (sdk / "bin").mkdir()
            (sdk / "bin" / "glslc").write_text("", encoding="utf-8")
            (sdk / "lib").mkdir()
            (sdk / "lib" / "libvulkan.so").write_text("", encoding="utf-8")
            with (
                patch.dict(os.environ, {"VULKAN_SDK": str(sdk)}),
                patch.object(whisper_build.platform_api, "EXECUTABLE_SUFFIX", ""),
                patch.object(linux_toolchain.shutil, "which", return_value="tool"),
            ):
                _, cmake, ninja, found = linux_toolchain.toolchain()
            self.assertEqual(found, sdk)
            self.assertEqual((cmake, ninja), ("tool", "tool"))

    def test_a_build_target_may_name_its_own_commit(self):
        target = build_all.BuildTarget(
            "fixture", "Fixture", (), Path("binary.exe"), ("true",), Path("."), commit=lambda: "abc"
        )
        self.assertEqual(build_all.source_commit(target), "abc")


class BuildStatusTests(unittest.TestCase):
    def target(self, root: Path) -> build_all.BuildTarget:
        return build_all.BuildTarget("fixture", "Fixture", (root,), root / "binary.exe", ("true",), root)

    def test_build_status_distinguishes_missing_stale_and_current(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            target = self.target(root)
            with (
                patch.object(build_all, "source_commit", return_value="abc"),
                patch.object(build_all, "BUILD_STATE", root / "builds.json"),
            ):
                self.assertEqual(build_all.status(target)[0], "missing")
                target.binary.write_bytes(b"exe")
                self.assertEqual(build_all.status(target)[0], "no record")
                build_all._record(target, "old", 1.0)
                self.assertEqual(build_all.status(target)[0], "stale")
                build_all._record(target, "abc", 1.0)
                self.assertEqual(build_all.status(target)[0], "current")

    def test_a_build_that_clones_its_source_is_not_refused(self):
        """the Windows SDK bin rides PATH so lld-link finds mt.exe for the manifest."""
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            target = build_all.BuildTarget(
                "fixture", "Fixture", (root,), root / "binary.exe", ("true",), root, clones_source=True
            )
            with (
                patch.object(build_all, "source_commit", side_effect=[None, "abc"]),
                patch.object(build_all.subprocess, "run") as run,
                patch.object(build_all, "_record") as record,
            ):
                self.assertEqual(build_all.run_builds([target]), 0)
            self.assertEqual(record.call_args.args[1], "abc")
            bin_dir = platform_api.build_tool_bin_dir()
            if bin_dir is not None:
                self.assertTrue(run.call_args.kwargs["env"]["PATH"].startswith(str(bin_dir)))

    def test_a_build_without_source_or_clone_is_refused(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            target = build_all.BuildTarget("fixture", "Fixture", (root,), root / "binary.exe", ("true",), root)
            with (
                patch.object(build_all, "source_commit", return_value=None),
                patch.object(build_all.subprocess, "run") as run,
                patch.object(build_all, "_record") as record,
            ):
                self.assertEqual(build_all.run_builds([target]), 1)
            run.assert_not_called()
            record.assert_not_called()

    def test_a_missing_source_is_not_a_build(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            target = self.target(root)
            with patch.object(build_all, "source_commit", return_value=None):
                self.assertEqual(build_all.status(target), ("source missing", None, None))
