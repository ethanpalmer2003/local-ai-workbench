"""Binary and archive update behavior, split from the update source suite."""

import io
import unittest
import zipfile
from pathlib import Path

from scripts.download.frameworks import update_shared as updater
from scripts.tests.shared.http_fixtures import http_response
from scripts.tests.shared.paths import CasePaths


class FrameworkUpdateArchives(unittest.TestCase):
    def test_binary_update_preserves_old_installation_in_trash(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            frameworks = root / "frameworks"
            destination = frameworks / "tool"
            destination.mkdir(parents=True)
            (destination / "tool.exe").write_bytes(b"old installation")
            scratch = root / "scratch"
            scratch.mkdir()
            hooks = updater.UpdateHooks(http_get=lambda *_args, **_kwargs: http_response(b"new installation"))
            asset: updater.Asset = {"name": "tool.exe", "browser_download_url": "https://example.test/tool.exe"}
            updater.update_tool(
                asset, destination, scratch, "tool.exe", hooks=hooks, frameworks_dir=frameworks, base_dir=root
            )
            self.assertEqual((destination / "tool.exe").read_bytes(), b"new installation")
            backups = list((root / "trash").glob("*/*/tool.exe"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_bytes(), b"old installation")

    def test_release_archive_build_folders_are_flattened_to_install_root(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            scratch = root / "scratch"
            scratch.mkdir()
            archive = io.BytesIO()
            with zipfile.ZipFile(archive, "w") as output:
                prefix = "build/windows-vulkan-release/bin/"
                output.writestr(prefix + "audiocpp_server.exe", b"server")
                output.writestr(prefix + "ggml-vulkan.dll", b"backend")
                output.writestr(prefix + "model_specs/ming3_audio.json", b"{}")
            hooks = updater.UpdateHooks(http_get=lambda *_args, **_kwargs: http_response(archive.getvalue()))
            target = root / "frameworks/audiocpp/vulkan"
            updater.update_tool(
                {"name": "audio.zip", "browser_download_url": "https://example.test/audio.zip"},
                target,
                scratch,
                "audiocpp_server.exe",
                hooks=hooks,
                frameworks_dir=root / "frameworks",
                base_dir=root,
            )
            self.assertTrue((target / "audiocpp_server.exe").is_file())
            self.assertTrue((target / "ggml-vulkan.dll").is_file())
            self.assertTrue((target / "model_specs/ming3_audio.json").is_file())
            self.assertFalse((target / "build").exists())
