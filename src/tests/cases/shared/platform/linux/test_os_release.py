"""Ubuntu host release detection for versioned Linux release assets."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from src.shared.platform import framework_releases
from src.shared.platform.linux import os_release


class UbuntuReleaseVersionTests(unittest.TestCase):
    def test_mint_reads_the_ubuntu_release_from_upstream_lsb_release(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            os_release_file = root / "os-release"
            upstream = root / "lsb-release"
            os_release_file.write_text(
                'ID=linuxmint\nVERSION_ID="27"\nID_LIKE="ubuntu debian"\nUBUNTU_CODENAME=resolute\n', encoding="utf-8"
            )
            upstream.write_text(
                "DISTRIB_ID=Ubuntu\nDISTRIB_RELEASE=26.04\nDISTRIB_CODENAME=resolute\n", encoding="utf-8"
            )
            version = os_release.ubuntu_release_version(os_release=os_release_file, upstream_lsb_release=upstream)
        self.assertEqual(version, "26.04")

    def test_ubuntu_reads_its_own_release(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            os_release_file = root / "os-release"
            os_release_file.write_text('ID=ubuntu\nVERSION_ID="26.04"\n', encoding="utf-8")
            version = os_release.ubuntu_release_version(
                os_release=os_release_file, upstream_lsb_release=root / "missing"
            )
        self.assertEqual(version, "26.04")

    def test_mint_without_upstream_metadata_does_not_use_the_mint_version(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            os_release_file = root / "os-release"
            os_release_file.write_text('ID=linuxmint\nVERSION_ID="27"\nID_LIKE="ubuntu debian"\n', encoding="utf-8")
            version = os_release.ubuntu_release_version(
                os_release=os_release_file, upstream_lsb_release=root / "missing"
            )
        self.assertIsNone(version)

    def test_ubuntu_asset_versions_prefer_the_host_release_then_fallback(self):
        with mock.patch(
            "src.shared.platform.framework_releases.platform_api.ubuntu_release_version", return_value="26.04"
        ):
            self.assertEqual(framework_releases.ubuntu_asset_versions(), ("26.04", "24.04"))
        with mock.patch(
            "src.shared.platform.framework_releases.platform_api.ubuntu_release_version", return_value="24.04"
        ):
            self.assertEqual(framework_releases.ubuntu_asset_versions(), ("24.04",))
        with mock.patch(
            "src.shared.platform.framework_releases.platform_api.ubuntu_release_version", return_value=None
        ):
            self.assertEqual(framework_releases.ubuntu_asset_versions(), ("24.04",))

    def test_expand_ubuntu_pattern_returns_ordered_regexes(self):
        pattern = r"^sd-master-.*-bin-Linux-Ubuntu-{ubuntu_version}-x86_64-vulkan\.zip$"
        expanded = framework_releases.expand_ubuntu_pattern(pattern, ("26.04", "24.04"))
        self.assertEqual(len(expanded), 2)
        self.assertIn(r"Ubuntu-26\.04-", expanded[0])
        self.assertIn(r"Ubuntu-24\.04-", expanded[1])
        self.assertEqual(framework_releases.expand_ubuntu_pattern("plain", ("26.04",)), ("plain",))


if __name__ == "__main__":
    unittest.main()
