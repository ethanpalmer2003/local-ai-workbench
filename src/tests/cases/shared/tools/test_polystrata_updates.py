"""Shared GitHub release installer and PolyStrata prebuilt tests."""

import io
import json
import tarfile
import unittest
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.config import project_config as project_cfg
from src.download.frameworks import framework_catalog as cfg
from src.download.frameworks import update_shared as updater
from src.tests.shared.framework_update_fixtures import FakeHttpResponse, FakeJson
from src.tests.shared.paths import CasePaths


def _sample_asset(pattern: str) -> str:
    return pattern.lstrip("^").rstrip("$").replace("\\.", ".").replace(".*", "x").replace("[0-9a-f]+", "abc123")


def _current_release_names() -> tuple[bool, str, str]:
    from src.shared.platform import api as platform_api
    from src.shared.platform import framework_releases

    names = framework_releases.assets("OTHER", platform_api.TARGET)
    main_name = _sample_asset(names["polystrata_asset"])
    engine_name = _sample_asset(names["polystrata_engine"])
    return main_name.endswith(".zip"), main_name, engine_name


class PolyStrataReleaseUpdates(unittest.TestCase):
    def test_github_release_names_live_in_one_shared_table(self):
        from src.shared.platform import framework_releases

        linux = framework_releases.assets("OTHER", "linux")
        windows = framework_releases.assets("OTHER", "windows")
        payload = framework_releases.table()
        self.assertIn("polystrata_asset", payload["other"]["linux"])
        self.assertIn("polystrata_asset", payload["other"]["windows"])
        self.assertTrue(linux["polystrata_asset"].endswith(r"\.tar\.gz$"))
        self.assertTrue(windows["polystrata_asset"].endswith(r"\.zip$"))
        self.assertNotEqual(linux["polystrata_asset"], windows["polystrata_asset"])
        self.assertNotEqual(linux["polystrata_engine"], windows["polystrata_engine"])

    def test_polystrata_tracks_its_prebuilt_release(self):
        from src.shared.platform import api as platform_api

        tool = next(tool for tool in cfg.TOOLS if tool.name == "polystrata")
        expected_exe = "bin/polystrata.cmd" if platform_api.TARGET == "windows" else "bin/polystrata"
        self.assertEqual(
            (tool.repo, tool.exe, tool.release_type, tool.rebuild_required, tool.in_use),
            ("simplexai-labs/PolyStrata", expected_exe, cfg.ReleaseType.RELEASE, False, True),
        )
        self.assertTrue(tool.asset_pattern)
        self.assertEqual(project_cfg.framework_install_dir("polystrata").parts[-2:], ("llm", "polystrata"))

    def test_polystrata_release_resolver_requires_both_archives(self):
        from src.download.frameworks.shared import polystrata as poly_updates

        tool = next(tool for tool in cfg.TOOLS if tool.name == "polystrata")
        _zipped, main_name, engine_name = _current_release_names()
        now = datetime.now(UTC)
        main = {"name": main_name, "browser_download_url": "https://example.test/main"}
        engine = {"name": engine_name, "browser_download_url": "https://example.test/engine"}
        payload = [
            {
                "tag_name": "v0.2.20-poly.20",
                "published_at": (now - timedelta(days=30)).isoformat(),
                "prerelease": False,
                "assets": [main],
            },
            {
                "tag_name": "v0.2.20-poly.19",
                "published_at": (now - timedelta(days=20)).isoformat(),
                "prerelease": False,
                "assets": [main, engine],
            },
        ]
        release, asset = poly_updates.polystrata_release(tool, hooks=updater.UpdateHooks(get_json=FakeJson(payload)))
        self.assertEqual(release["tag_name"], "v0.2.20-poly.19")
        self.assertEqual(asset["name"], main_name)
        self.assertEqual([item["name"] for item in asset.get("companions", [])], [engine_name])

    def test_polystrata_installer_extracts_archives_and_writes_config(self):
        from src.download.frameworks.shared import polystrata as poly_updates
        from src.shared.platform import api as platform_api

        tool = next(tool for tool in cfg.TOOLS if tool.name == "polystrata")
        zipped, main_name, engine_name = _current_release_names()
        engine_exe = "strata-poly" + platform_api.EXECUTABLE_SUFFIX
        lib_dir = "rocm/bin" if zipped else "rocm/lib"
        prefix = "polystrata-0.2.20-poly.19/"

        def archive_bytes(entries: dict[str, bytes]) -> bytes:
            buffer = io.BytesIO()
            if zipped:
                with zipfile.ZipFile(buffer, "w") as archive:
                    for name, data in entries.items():
                        archive.writestr(name, data)
            else:
                with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
                    for name, data in entries.items():
                        info = tarfile.TarInfo(name)
                        info.size = len(data)
                        archive.addfile(info, io.BytesIO(data))
            return buffer.getvalue()

        main = archive_bytes({prefix + tool.exe: b"cli", prefix + "python/python": b"python"})
        engine = archive_bytes({engine_exe: b"engine", lib_dir + "/runtime": b"runtime"})
        archives = {"https://example.test/main": main, "https://example.test/engine": engine}
        asset: updater.Asset = {
            "name": main_name,
            "browser_download_url": "https://example.test/main",
            "companions": [{"name": engine_name, "browser_download_url": "https://example.test/engine"}],
        }
        hooks = updater.UpdateHooks(http_get=lambda url, **_kwargs: FakeHttpResponse(archives[url]))
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            framework = root / "frameworks"
            destination = framework / "llm" / "polystrata"
            poly_updates.install_polystrata(
                asset, destination, root / "temp", tool.exe, hooks=hooks, frameworks_dir=framework, base_dir=root
            )
            self.assertTrue((destination / tool.exe).is_file())
            self.assertTrue((destination / "terminal" / "engine-poly" / engine_exe).is_file())
            config = json.loads((destination / "terminal" / "strata-qwen4-ud-iq4_xs.json").read_text(encoding="utf-8"))
            self.assertEqual(config["exe"], str(destination / "terminal" / "engine-poly" / engine_exe))
            self.assertEqual(config["lib_dirs"], [str(destination / "terminal" / "engine-poly" / lib_dir)])
            self.assertEqual(config["model_name"], "qwen4-35b-a3b-ud-iq4_xs")
            self.assertEqual(config["args"][config["args"].index("--max-context") + 1], "131072")
