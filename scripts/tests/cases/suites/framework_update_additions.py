"""Release asset installs and the support files that now carry them."""

import contextlib
import io
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.config import project_config as project_cfg
from scripts.download.frameworks import framework_catalog as cfg
from scripts.download.frameworks import update_shared as updater
from scripts.download.frameworks.audiocpp import setup_mecab
from scripts.download.frameworks.audiocpp import updates as audiocpp_updates
from scripts.download.frameworks.shared import other_updates
from scripts.tests.shared.paths import CasePaths


class FrameworkUpdateAdditions(unittest.TestCase):
    def test_espeak_tracks_its_release_and_unpacks_only_what_audiocpp_loads(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "audiocpp/additions/espeak-ng")
        self.assertEqual(tool.release_type, cfg.ReleaseType.DATE)
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            destination = root / "install"
            installed = destination / "eSpeak NG"
            installed.mkdir(parents=True)
            (installed / "libespeak-ng.dll").write_bytes(b"old")
            package = root / "espeak-ng.msi"
            package.write_bytes(b"msi")

            def extract(command, **_kwargs):
                self.assertEqual(command[1], "/a")
                target = Path(command[-1].split("=", 1)[1]) / "eSpeak NG"
                target.mkdir(parents=True)
                (target / "libespeak-ng.dll").write_bytes(b"new")
                return subprocess.CompletedProcess(command, 0, "", "")

            asset: updater.Asset = {
                "name": "espeak-ng.msi",
                "browser_download_url": "https://example.test/espeak-ng.msi",
            }
            (root / "work").mkdir()
            with (
                patch.object(audiocpp_updates.shared, "download_asset", return_value=package),
                patch.object(
                    audiocpp_updates.shared, "archive_path", side_effect=lambda path, _root: shutil.rmtree(path)
                ) as archive,
                patch.object(audiocpp_updates.subprocess, "run", side_effect=extract),
            ):
                audiocpp_updates.extract_espeak(asset, destination, root / "work", tool.exe)
            archive.assert_called_once()
            self.assertEqual((installed / "libespeak-ng.dll").read_bytes(), b"new")

    def test_a_package_without_the_native_library_fails_instead_of_installing(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "audiocpp/additions/espeak-ng")
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            package = root / "espeak-ng.msi"
            package.write_bytes(b"msi")
            asset: updater.Asset = {
                "name": "espeak-ng.msi",
                "browser_download_url": "https://example.test/espeak-ng.msi",
            }
            (root / "work").mkdir()
            with (
                patch.object(audiocpp_updates.shared, "download_asset", return_value=package),
                patch.object(
                    audiocpp_updates.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")
                ),
                self.assertRaises(updater.UpdateError),
            ):
                audiocpp_updates.extract_espeak(asset, root / "install", root / "work", tool.exe)

    def test_mecab_follows_the_wheel_version_and_installs_only_when_applying(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "audiocpp/additions/mecab")
        self.assertEqual(tool.release_type, cfg.ReleaseType.PYPI)
        self.assertEqual(tool.package, "mecab-python3")
        summary = updater.UpdateSummary()
        with (
            patch.object(setup_mecab, "latest_wheel", return_value=("1.0.13", "https://example.test/mecab.whl")),
            patch.object(setup_mecab, "installed_version", return_value="1.0.12"),
            patch.object(setup_mecab, "install") as install,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            audiocpp_updates.process_pypi(tool, Path("unused"), Path("unused"), True, summary)
        install.assert_not_called()
        self.assertTrue(summary.available[0].startswith(tool.name))
        with (
            patch.object(setup_mecab, "latest_wheel", return_value=("1.0.13", "https://example.test/mecab.whl")),
            patch.object(setup_mecab, "installed_version", return_value="1.0.12"),
            patch.object(setup_mecab, "install") as install,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            audiocpp_updates.process_pypi(tool, Path("unused"), Path("unused"), False, summary)
        install.assert_called_once()

    def test_a_current_wheel_reports_no_update(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "audiocpp/additions/mecab")
        summary = updater.UpdateSummary()
        with (
            patch.object(setup_mecab, "latest_wheel", return_value=("1.0.13", "https://example.test/mecab.whl")),
            patch.object(setup_mecab, "installed_version", return_value="1.0.13"),
            patch.object(setup_mecab, "install") as install,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            audiocpp_updates.process_pypi(tool, Path("unused"), Path("unused"), False, summary)
        install.assert_not_called()
        self.assertTrue(summary.current[0].startswith(tool.name))

    def test_parakeet_streaming_library_comes_from_the_official_asset(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "asr/parakeetcpp/cpu-stream")
        self.assertEqual(tool.release_type, cfg.ReleaseType.DATE)
        self.assertTrue(tool.in_use)
        self.assertNotIn(tool.name, {parked.name for parked in cfg.TOOLS if parked.rebuild_required})

    def test_koboldcpp_installs_the_unpacked_release_tree(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "koboldcpp")
        self.assertEqual(tool.exe, project_cfg.KOBOLDCPP_EXE.name)
        self.assertIs(updater.INSTALLERS["koboldcpp"], other_updates.install_koboldcpp)
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            frameworks = root / "frameworks"
            destination = frameworks / "llm/koboldcpp"
            destination.mkdir(parents=True)
            (destination / "old.txt").write_text("old", encoding="utf-8")
            temporary = root / "work"
            temporary.mkdir()
            package = temporary / "koboldcpp-nocuda.exe"
            package.write_bytes(b"release")
            asset: updater.Asset = {
                "name": "koboldcpp-nocuda.exe",
                "browser_download_url": "https://example.test/koboldcpp-nocuda.exe",
            }

            def unpack(command, **kwargs):
                staged = Path(command[2])
                self.assertEqual(command[:2], [str(package), "--unpack"])
                self.assertEqual(list(staged.iterdir()), [])
                self.assertEqual(kwargs["env"]["TEMP"], str(temporary))
                (staged / tool.exe).write_bytes(b"launcher")
                (staged / "koboldcpp.py").write_text("print('ok')\n", encoding="utf-8")
                return subprocess.CompletedProcess(command, 0, "unpacked\n", "")

            with (
                patch.object(project_cfg, "FRAMEWORKS_DIR", frameworks),
                patch.object(project_cfg, "BASE_DIR", root),
                patch.object(other_updates.shared, "download_asset", return_value=package),
                patch.object(other_updates.subprocess, "run", side_effect=unpack),
            ):
                other_updates.install_koboldcpp(asset, destination, temporary, tool.exe)
            self.assertTrue((destination / tool.exe).is_file())
            self.assertTrue((destination / "koboldcpp.py").is_file())
            self.assertFalse((destination / "old.txt").exists())
            self.assertEqual(len(list((root / "trash").glob("*/*/koboldcpp*"))), 1)

    def test_koboldcpp_unpack_failure_leaves_install_untouched(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "koboldcpp")
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            frameworks = root / "frameworks"
            destination = frameworks / "llm/koboldcpp"
            destination.mkdir(parents=True)
            (destination / "keep.txt").write_text("keep", encoding="utf-8")
            temporary = root / "work"
            temporary.mkdir()
            package = temporary / "koboldcpp-nocuda.exe"
            package.write_bytes(b"release")
            asset: updater.Asset = {
                "name": "koboldcpp-nocuda.exe",
                "browser_download_url": "https://example.test/koboldcpp-nocuda.exe",
            }
            with (
                patch.object(project_cfg, "FRAMEWORKS_DIR", frameworks),
                patch.object(other_updates.shared, "download_asset", return_value=package),
                patch.object(
                    other_updates.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "oops\n", "")
                ),
                self.assertRaisesRegex(updater.UpdateError, "unpack failed"),
            ):
                other_updates.install_koboldcpp(asset, destination, temporary, tool.exe)
            self.assertEqual((destination / "keep.txt").read_text(encoding="utf-8"), "keep")
