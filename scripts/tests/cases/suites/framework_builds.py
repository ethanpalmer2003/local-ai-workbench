"""Build targets: which entries compile, how a build starts, and the records that describe them."""

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.config import project_config as project_cfg
from scripts.download.frameworks import build_frameworks as build_all
from scripts.download.frameworks import update_shared as updater
from scripts.download.frameworks.asr import whispercpp as whisper_build
from scripts.download.frameworks.audiocpp import updates as audiocpp_updates
from scripts.tests.shared.paths import CasePaths


class FrameworkBuilds(unittest.TestCase):
    def test_build_command_targets_are_the_sources_compiled_by_hand(self):
        targets = build_all.targets()
        self.assertEqual([target.name for target in targets], ["audiocpp", "avalon", "hrx", "rdna", "whisper"])
        self.assertEqual(targets[1].build_command[:2], ("cmake", "--build"))
        self.assertEqual(targets[0].binary, project_cfg.AUDIOCPP_ROCM_BUILD_DIR / "audiocpp_server.exe")
        self.assertIn("scripts.download.frameworks.audiocpp.updates", targets[0].build_command)
        self.assertIn("scripts.download.frameworks.asr.whispercpp", targets[4].build_command)

    def test_a_plain_build_skips_the_deferred_arms(self):
        self.assertEqual(
            [target.name for target in build_all.buildable(build_all.targets())], ["avalon", "rdna", "whisper"]
        )
        self.assertEqual([target.name for target in build_all.buildable(build_all.targets(["audiocpp"]))], [])
        self.assertEqual([target.name for target in build_all.targets(["audiocpp"])], ["audiocpp"])
        # - a deferred build still runs when it is named
        self.assertEqual([target.name for target in build_all.targets(["hrx"])], ["hrx"])

    def test_the_audiocpp_build_compiles_the_current_checkout_without_moving_it(self):
        with (
            patch.object(audiocpp_updates, "process_audiocpp_hip", return_value=True) as build,
            patch.object(updater, "process_source") as source,
            patch.object(audiocpp_updates, "hip_build_tool", return_value=audiocpp_updates.TOOLS[-1]),
        ):
            self.assertEqual(audiocpp_updates.main(["--build"]), 0)
        self.assertFalse(build.call_args.kwargs["update_source"])
        source.assert_not_called()

    def test_a_local_build_reads_the_checked_out_commit(self):
        tool = audiocpp_updates.hip_build_tool()
        with (
            CasePaths(__file__).temporary_directory() as folder,
            patch.object(audiocpp_updates, "_require_clean_source"),
            patch.object(audiocpp_updates.project_cfg, "framework_install_dir", return_value=Path(folder)),
            patch.object(audiocpp_updates, "_local_commit", return_value="0125a991") as local,
            patch.object(audiocpp_updates.shared.github, "get_json") as network,
            patch.object(audiocpp_updates, "find_audiocpp_rocm_path", side_effect=updater.UpdateError("no rocm")),
            self.assertRaises(updater.UpdateError),
        ):
            audiocpp_updates.process_audiocpp_hip(tool, Path(folder), Path(folder), False, update_source=False)
        local.assert_called_once()
        network.assert_not_called()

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
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            target = build_all.BuildTarget(
                "fixture", "Fixture", (root,), root / "binary.exe", ("true",), root, clones_source=True
            )
            with (
                patch.object(build_all, "source_commit", side_effect=[None, "abc"]),
                patch.object(build_all.subprocess, "run"),
                patch.object(build_all, "_record") as record,
            ):
                self.assertEqual(build_all.run_builds([target]), 0)
            self.assertEqual(record.call_args.args[1], "abc")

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
