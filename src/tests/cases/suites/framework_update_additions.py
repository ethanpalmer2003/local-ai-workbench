"""Release asset installs and the support files that now carry them."""

import contextlib
import io
import subprocess
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.config import project_config as project_cfg
from src.download.frameworks import framework_catalog as cfg
from src.download.frameworks import update_shared as updater
from src.download.frameworks.shared import other_updates
from src.download.frameworks.speech.both.audiocpp import updates as audiocpp_updates
from src.download.frameworks.speech.both.audiocpp.windows import espeak as audiocpp_espeak
from src.tests.shared.paths import CasePaths


class FakeMecab:
    def __init__(self, latest: str, installed: str, uploaded_at: str = "2020-01-01T00:00:00Z") -> None:
        self.latest = latest
        self.installed = installed
        self.uploaded_at = uploaded_at
        self.calls: list[tuple[object, ...]] = []

    def latest_wheel(self, package: str) -> tuple[str, str, str]:
        self.calls.append(("latest_wheel", package))
        return self.latest, "https://example.test/mecab.whl", self.uploaded_at

    def installed_version(self, root: Path) -> str | None:
        self.calls.append(("installed_version", root))
        return self.installed

    def install(self, wheel_url: str, root: Path, version: str) -> None:
        self.calls.append(("install", wheel_url, root, version))


class FrameworkUpdateAdditions(unittest.TestCase):
    def test_espeak_tracks_its_release_and_unpacks_only_what_audiocpp_loads(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "speech/both/audiocpp/additions/espeak-ng")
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
            audiocpp_espeak.extract_espeak(
                asset,
                destination,
                root / "work",
                tool.exe,
                download=lambda _asset, _temporary: package,
                runner=extract,
                frameworks_dir=root,
                base_dir=root,
            )
            self.assertEqual((installed / "libespeak-ng.dll").read_bytes(), b"new")
            archived = list((root / "trash").rglob("libespeak-ng.dll"))
            self.assertEqual([path.read_bytes() for path in archived], [b"old"])

    def test_a_package_without_the_native_library_fails_instead_of_installing(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "speech/both/audiocpp/additions/espeak-ng")
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            package = root / "espeak-ng.msi"
            package.write_bytes(b"msi")
            asset: updater.Asset = {
                "name": "espeak-ng.msi",
                "browser_download_url": "https://example.test/espeak-ng.msi",
            }
            (root / "work").mkdir()
            with self.assertRaises(updater.UpdateError):
                audiocpp_espeak.extract_espeak(
                    asset,
                    root / "install",
                    root / "work",
                    tool.exe,
                    download=lambda _asset, _temporary: package,
                    runner=lambda command, **_kwargs: subprocess.CompletedProcess(command, 0, "", ""),
                    frameworks_dir=root,
                    base_dir=root,
                )

    def test_mecab_follows_the_wheel_version_and_installs_only_when_applying(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "speech/both/audiocpp/additions/mecab")
        self.assertEqual(tool.release_type, cfg.ReleaseType.PYPI)
        self.assertEqual(tool.package, "mecab-python3")
        summary = updater.UpdateSummary()
        checking = FakeMecab("1.0.13", "1.0.12")
        with contextlib.redirect_stdout(io.StringIO()):
            audiocpp_updates.process_pypi(tool, Path("unused"), Path("unused"), True, summary, backend=checking)
        self.assertNotIn("install", [call[0] for call in checking.calls])
        self.assertTrue(summary.available[0].startswith(tool.name))
        applying = FakeMecab("1.0.13", "1.0.12")
        with contextlib.redirect_stdout(io.StringIO()):
            audiocpp_updates.process_pypi(tool, Path("destination"), Path("unused"), False, summary, backend=applying)
        installs = [call for call in applying.calls if call[0] == "install"]
        self.assertEqual(installs, [("install", "https://example.test/mecab.whl", Path("destination"), "1.0.13")])

    def test_a_fresh_wheel_is_deferred_by_the_cooldown(self):
        """an upload inside the window records current and installs nothing."""
        tool = next(tool for tool in cfg.TOOLS if tool.name == "speech/both/audiocpp/additions/mecab")
        fresh = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        summary = updater.UpdateSummary()
        backend = FakeMecab("1.0.13", "1.0.12", uploaded_at=fresh)
        with contextlib.redirect_stdout(io.StringIO()):
            audiocpp_updates.process_pypi(tool, Path("destination"), Path("unused"), False, summary, backend=backend)
        self.assertNotIn("install", [call[0] for call in backend.calls])
        self.assertTrue(summary.current[0].startswith(tool.name))
        self.assertEqual(summary.available, [])

    def test_a_current_wheel_reports_no_update(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "speech/both/audiocpp/additions/mecab")
        summary = updater.UpdateSummary()
        backend = FakeMecab("1.0.13", "1.0.13")
        with contextlib.redirect_stdout(io.StringIO()):
            audiocpp_updates.process_pypi(tool, Path("unused"), Path("unused"), False, summary, backend=backend)
        self.assertNotIn("install", [call[0] for call in backend.calls])
        self.assertTrue(summary.current[0].startswith(tool.name))

    def test_parakeet_streaming_library_comes_from_the_official_asset(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "speech/asr/parakeetcpp/cpu-stream")
        self.assertEqual(tool.release_type, cfg.ReleaseType.DATE)
        self.assertFalse(tool.in_use)
        self.assertIn("deactivated", tool.deferred_reason)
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
                (staged / "_internal").mkdir()
                (staged / "_internal" / "koboldcpp.py").write_text("print('ok')\n", encoding="utf-8")
                return subprocess.CompletedProcess(command, 0, "unpacked\n", "")

            other_updates.install_koboldcpp(
                asset,
                destination,
                temporary,
                tool.exe,
                download=lambda _asset, _temporary: package,
                runner=unpack,
                frameworks_dir=frameworks,
                base_dir=root,
            )
            self.assertTrue((destination / tool.exe).is_file())
            self.assertTrue((destination / "_internal" / "koboldcpp.py").is_file())
            self.assertFalse((destination / "old.txt").exists())
            self.assertEqual(len(list((root / "trash").glob("*/*/old.txt"))), 1)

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
            with self.assertRaisesRegex(updater.UpdateError, "unpack failed"):
                other_updates.install_koboldcpp(
                    asset,
                    destination,
                    temporary,
                    tool.exe,
                    download=lambda _asset, _temporary: package,
                    runner=lambda command, **_kwargs: subprocess.CompletedProcess(command, 0, "oops\n", ""),
                    frameworks_dir=frameworks,
                    base_dir=root,
                )
            self.assertEqual((destination / "keep.txt").read_text(encoding="utf-8"), "keep")
