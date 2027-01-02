"""Host prerequisite checking, aged version sources and update dispatch."""

import contextlib
import io
import tempfile
import unittest
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.download.frameworks import prerequisite_sources as sources
from src.download.frameworks import prerequisites

NOW = datetime(2026, 12, 20, tzinfo=UTC)
OLD = NOW.timestamp() - 10 * 86400
YOUNG = NOW.timestamp() - 86400


class FakeResponse:
    def __init__(self, payload: object = None, text: str = "", headers: dict[str, str] | None = None) -> None:
        self.payload = payload
        self.text = text or ""
        self.headers = headers or {}

    def json(self) -> object:
        return self.payload

    def raise_for_status(self) -> None:
        return None

    def iter_content(self, chunk_size: int) -> list[bytes]:
        return [self.text.encode("utf-8")]


def _runtime(**kwargs: Any):
    defaults: dict[str, Any] = {
        "target": "linux",
        "platform_dir": Path("sample"),
        "tool_bin_dir": Path("sample-tools"),
        "now": lambda: NOW,
        "which": lambda _name: None,
        "run": lambda _command: (1, ""),
    }
    defaults.update(kwargs)
    return sources.SourceRuntime(**defaults)


class VersionTests(unittest.TestCase):
    def test_version_tuples_compare_four_part_vendor_versions(self):
        self.assertEqual(sources.version_tuple("v1.4.370.0"), (1, 4, 370, 0))
        self.assertEqual(sources.version_tuple("cmake version 4.2.3"), (4, 2, 3, 0))
        self.assertIsNone(sources.version_tuple("no version"))

    def test_version_display_keeps_vendor_spelling(self):
        self.assertEqual(sources.version_display("cmake version 4.2.3"), "4.2.3")
        self.assertEqual(sources.version_display("1.4.370.0"), "1.4.370.0")


class WheelTests(unittest.TestCase):
    def test_wheel_extraction_skips_directory_entries_with_the_binary_name(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "package.whl"
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("cmake/", b"")
                bundle.writestr("cmake/data/bin/cmake", b"binary")
            binary = sources._extract_wheel_binary(archive, "cmake", root)
            self.assertEqual(binary.read_bytes(), b"binary")

    def test_wheel_data_payloads_land_beside_the_binary_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "package.whl"
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("cmake/data/share/cmake-4.5/Modules/foo.cmake", b"module")
            destination = root / "tools"
            sources._extract_wheel_data(archive, destination)
            self.assertEqual((destination / "share" / "cmake-4.5" / "Modules" / "foo.cmake").read_text(), "module")


class TheRockTests(unittest.TestCase):
    def test_stable_index_picks_the_newest_aged_archive(self):
        index = (
            "const files = ["
            f'{{"name": "therock-dist-linux-gfx110X-all-10.2.0.tar.gz", "mtime": {OLD}}},'
            f'{{"name": "therock-dist-linux-gfx110X-all-10.3.0.tar.gz", "mtime": {YOUNG}}},'
            f'{{"name": "therock-dist-linux-gfx110X-all-tests-10.2.0.tar.gz", "mtime": {OLD}}}'
            "];"
        )
        runtime = _runtime(get=lambda *_args, **_kwargs: FakeResponse(text=index))
        releases = sources.therock_releases(runtime)
        self.assertEqual([release.version for release in releases], ["10.3.0", "10.2.0"])
        latest = sources.therock_latest(runtime)
        self.assertIsNotNone(latest)
        assert latest is not None
        self.assertEqual(latest.version, "10.2.0")

    def test_marker_version_is_preferred_from_the_installation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "therock-dist-linux-gfx110X-all-10.2.0"
            marker = root / ".info" / "version"
            marker.parent.mkdir(parents=True)
            marker.write_text("10.2.0\n", encoding="utf-8")
            self.assertEqual(sources.therock_version(root), "10.2.0")
            self.assertEqual(sources.therock_version(Path(folder) / "therock-dist-linux-gfx110X-all-10.4.0"), "10.4.0")


class VulkanTests(unittest.TestCase):
    def test_latest_skips_a_young_release(self):
        def head(url, **_kwargs):
            stamp = "Sat, 19 Dec 2026 00:00:00 GMT" if "1.4.371.0" in url else "Wed, 09 Dec 2026 00:00:00 GMT"
            return FakeResponse(headers={"last-modified": stamp})

        runtime = _runtime(get=lambda *_args, **_kwargs: FakeResponse(payload=["1.4.371.0", "1.4.370.0"]), head=head)
        self.assertEqual(sources.vulkan_latest(runtime), "1.4.370.0")

    def test_apt_print_uris_returns_only_package_urls(self):
        lines = (
            "apt-get --print-uris -y --no-install-recommends install hipcc\n"
            "'https://example.test/hipcc.deb' hipcc.deb 123 MD5Sum:abc\n"
            "'https://example.test/libamdhip64-dev.deb' libamdhip64-dev.deb 456 MD5Sum:def\n"
        )
        self.assertEqual(
            sources.ubuntu_rocm_urls(lines),
            ["https://example.test/hipcc.deb", "https://example.test/libamdhip64-dev.deb"],
        )

    def test_download_urls_match_the_platform_archive_names(self):
        self.assertTrue(
            sources.vulkan_download_url("1.4.370.0", "windows").endswith("vulkansdk-windows-X64-1.4.370.0.exe")
        )
        self.assertTrue(
            sources.vulkan_download_url("1.4.370.0", "linux").endswith("vulkansdk-linux-x86_64-1.4.370.0.tar.xz")
        )


class RowTests(unittest.TestCase):
    def test_a_missing_row_reports_the_latest_candidate(self):
        item = prerequisites.Prerequisite("CMake", lambda: None, lambda: "4.2.3")
        row = prerequisites._row(item)
        self.assertEqual((row.current, row.latest, row.status), ("not installed", "4.2.3", "missing"))

    def test_a_behind_row_is_available(self):
        item = prerequisites.Prerequisite("CMake", lambda: "4.1.0", lambda: "4.2.3")
        row = prerequisites._row(item)
        self.assertEqual(row.status, "available")

    def test_a_current_row_hides_the_redundant_latest(self):
        item = prerequisites.Prerequisite("CMake", lambda: "4.2.3", lambda: "4.2.3")
        row = prerequisites._row(item)
        self.assertEqual((row.current, row.latest, row.status), ("4.2.3", "-", "current"))

    def test_a_nested_vulkan_loader_library_is_detected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "VulkanSDK" / "1.4.370.0"
            (root / "bin").mkdir(parents=True)
            (root / "bin" / "glslc").write_text("", encoding="utf-8")
            (root / "lib" / "VulkanLoader" / "lib").mkdir(parents=True)
            (root / "lib" / "VulkanLoader" / "lib" / "libvulkan.so").write_text("", encoding="utf-8")
            self.assertEqual(prerequisites._vulkan_current(_runtime(platform_dir=Path(folder))), "1.4.370.0")

    def test_a_system_install_is_current_without_version_comparison(self):
        item = prerequisites.Prerequisite("Vulkan SDK", lambda: "system", lambda: "1.4.370.0")
        row = prerequisites._row(item)
        self.assertEqual(row.status, "current")

    def test_apply_runs_only_selected_actions_and_reports_failure(self):
        rows = [
            prerequisites.Row("CMake", "not installed", "4.2.3", "missing"),
            prerequisites.Row("Ninja", "1.0.0", "-", "current"),
        ]
        runtime = _runtime(get=lambda *_args, **_kwargs: FakeResponse(payload={"releases": {"4.2.3": []}}))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertTrue(prerequisites.apply(rows, runtime=runtime))
        self.assertIn("CMake update exited 1", output.getvalue())
        self.assertNotIn("Ninja", output.getvalue())


if __name__ == "__main__":
    unittest.main()
