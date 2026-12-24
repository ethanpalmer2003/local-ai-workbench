"""Framework source, git and desktop update behavior, split from the update suite."""

import contextlib
import io
import json
import re
import shutil
import unittest
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import requests

from scripts.config import project_config as project_cfg
from scripts.download.frameworks import framework_catalog as cfg
from scripts.download.frameworks import js_installs as npm_installer
from scripts.download.frameworks import update_frameworks as entry
from scripts.download.frameworks import update_shared as updater
from scripts.download.frameworks.llamacpp import rdna_release
from scripts.download.frameworks.loom import updates as loom_updates
from scripts.download.frameworks.shared import other_updates
from scripts.download.frameworks.speech.asr import whispercpp
from scripts.tests.shared.framework_update_fixtures import FakeJson, FakeResult, FakeRun
from scripts.tests.shared.http_fixtures import http_response
from scripts.tests.shared.paths import CasePaths

SELF_UPDATING_ROOTS = frozenset({"Strata", "coding_agents"})


class FakeTextResponse:
    def __init__(self, text: str):
        self.text = text

    def raise_for_status(self) -> None:
        return None


class FakeJsonResponse:
    def __init__(self, payload: dict[str, object]):
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, object]:
        return self.payload


def forbidden(*_args, **_kwargs):
    raise AssertionError("unexpected network or process call")


class FrameworkUpdateSources(unittest.TestCase):
    """a manifest the desktop and npm cases feed to the updater."""

    pi_tool = next(tool for tool in cfg.TOOLS if tool.package == "@earendil-works/pi-coding-agent")
    feed_yaml = (
        "version: 0.2.2-rc.1\n"
        "path: https://example.test/deepseek-harness-0.2.2-rc.1-win-x64.exe\n"
        "sha512: abc\n"
        "files:\n"
        "  - url: https://example.test/deepseek-harness-0.2.2-rc.1-win-x64.exe\n"
        "    sha512: abc\n"
        "    size: 293425336\n"
    )

    def _comfyui_tool(self):
        return next(tool for tool in cfg.TOOLS if tool.name == "comfyui/rocm")

    def _desktop_tool(self):
        return next(tool for tool in cfg.TOOLS if tool.name == "coding_agent/deepseek")

    def test_local_commit_in_a_dirty_tree_still_reports_a_merge(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "avalon")
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            run = FakeRun(
                [
                    FakeResult(stdout="base\n"),
                    FakeResult(returncode=1),
                    FakeResult(stdout="1\n", returncode=0),
                    FakeResult(stdout=" M ggml/src/ggml-cuda/moe-cache.cu\n"),
                ]
            )
            hooks = updater.UpdateHooks(
                get_json=FakeJson({"sha": "upstream"}), run=run, check_output=lambda *_args, **_kwargs: "base\n"
            )
            summary = updater.UpdateSummary()
            updater.process_source(tool, root, False, summary=summary, hooks=hooks)
            self.assertFalse(any("pull" in call[0] for call in run.calls))
            self.assertEqual(summary.manual_rebuild, ["avalon"])
            self.assertEqual(summary.source_build, [])

    def test_closed_desktop_app_is_queued_for_a_silent_install(self):
        tool = self._desktop_tool()
        urls: list[str] = []

        def get(url, **_kwargs):
            urls.append(url)
            return FakeTextResponse(self.feed_yaml)

        hooks = updater.UpdateHooks(
            http_get=get, installed_version=lambda _tool, _dest: "0.2.1-rc.5", app_running=lambda _dest: False
        )
        with CasePaths(__file__).temporary_directory() as folder, contextlib.redirect_stdout(io.StringIO()) as output:
            summary = updater.UpdateSummary()
            other_updates.process_desktop(tool, Path(folder), True, summary, hooks=hooks)
        self.assertEqual(urls, ["https://download.deepseek.com/dsh-desk/feeds/win-x64/nightly.yml"])
        self.assertIn("Status: UPDATE AVAILABLE", output.getvalue())
        self.assertEqual(summary.available, [tool.name])
        self.assertIn(tool.name, summary.apply_keys)

    def test_running_desktop_app_is_stopped_and_then_installed(self):
        tool = self._desktop_tool()
        stopped: list[Path] = []
        hooks = updater.UpdateHooks(
            http_get=lambda _url, **_kwargs: FakeTextResponse(self.feed_yaml),
            installed_version=lambda _tool, _dest: "0.2.1-rc.5",
            app_running=lambda _dest: True,
            stop_application=stopped.append,
        )
        with CasePaths(__file__).temporary_directory() as folder, contextlib.redirect_stdout(io.StringIO()) as output:
            summary = updater.UpdateSummary()
            other_updates.process_desktop(tool, Path(folder), True, summary, hooks=hooks)
        self.assertEqual(len(stopped), 1)
        self.assertIn("Status: UPDATE AVAILABLE", output.getvalue())
        self.assertEqual(summary.available, [tool.name])
        self.assertIn(tool.name, summary.apply_keys)

    def test_desktop_installer_runs_silently_and_verifies_the_version(self):
        tool = self._desktop_tool()
        installer = Path("C:/cache/deepseek-harness-0.2.2-rc.1-win-x64.exe")
        versions = ["0.2.1-rc.5", "0.2.2-rc.1"]

        def installed(_tool, _dest):
            return versions.pop(0)

        run = FakeRun([FakeResult(returncode=0)])
        hooks = updater.UpdateHooks(
            http_get=lambda _url, **_kwargs: FakeTextResponse(self.feed_yaml),
            installed_version=installed,
            app_running=lambda _dest: False,
            download_installer=lambda _tool, _details: installer,
            run=run,
        )
        with CasePaths(__file__).temporary_directory() as folder:
            summary = updater.UpdateSummary()
            with contextlib.redirect_stdout(io.StringIO()):
                other_updates.process_desktop(tool, Path(folder), False, summary, hooks=hooks)
        self.assertEqual(run.calls[0][0], [str(installer), "/S", f"/D={Path(folder)}"])
        self.assertEqual(summary.available, [tool.name])

    def test_missing_source_check_only_does_not_clone(self):
        run = FakeRun([])
        hooks = updater.UpdateHooks(get_json=FakeJson({"sha": "latest"}), run=run)
        with CasePaths(__file__).temporary_directory() as folder:
            self.assertEqual(
                updater.process_source(cfg.hrx_tools()[0], Path(folder) / "missing", True, hooks=hooks), "latest"
            )
        self.assertEqual(run.calls, [])

    def test_dirty_hrx_source_saves_binary_patch_and_never_pulls(self):
        tool = cfg.hrx_tools()[0]
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            run = FakeRun(
                [FakeResult(stdout="base\n"), FakeResult(stdout=" M queue.cpp\n"), FakeResult(stdout=b"binary patch\n")]
            )
            hooks = updater.UpdateHooks(
                get_json=FakeJson({"sha": "upstream"}), run=run, state_dir=root / "state" / "llamacpp"
            )
            self.assertEqual(updater.process_source(tool, root, False, hooks=hooks), "base")
            self.assertFalse(any("pull" in call[0] for call in run.calls))
            snapshot = next((root / "state/llamacpp/hrx/source-patches").rglob("local.patch"))
            self.assertEqual(snapshot.read_bytes(), b"binary patch\n")
            manifest = json.loads(snapshot.with_name("local-work-manifest.json").read_text(encoding="utf-8"))
            self.assertEqual((manifest["base"], manifest["upstream"]), ("base", "upstream"))

    def test_dirty_hrx_check_only_does_not_snapshot_or_pull(self):
        run = FakeRun([FakeResult(stdout="base\n"), FakeResult(stdout=" M queue.cpp\n")])
        snapshots: list[object] = []
        hooks = updater.UpdateHooks(
            get_json=FakeJson({"sha": "upstream"}),
            run=run,
            snapshot=lambda *args: snapshots.append(args) or Path("snapshot"),
        )
        with CasePaths(__file__).temporary_directory() as folder:
            self.assertEqual(updater.process_source(cfg.hrx_tools()[0], Path(folder), True, hooks=hooks), "base")
        self.assertEqual(snapshots, [])
        self.assertEqual(len(run.calls), 2)

    def test_committed_hrx_patches_require_merge_without_attempting_pull(self):
        run = FakeRun(
            [FakeResult(stdout="local\n"), FakeResult(stdout=""), FakeResult(returncode=1), FakeResult(stdout="2\n")]
        )
        hooks = updater.UpdateHooks(
            get_json=FakeJson({"sha": "upstream"}), run=run, check_output=lambda *_args, **_kwargs: "local\n"
        )
        with CasePaths(__file__).temporary_directory() as folder:
            self.assertEqual(updater.process_source(cfg.hrx_tools()[1], Path(folder), False, hooks=hooks), "local")
        self.assertFalse(any("pull" in call[0] for call in run.calls))

    def test_lemonade_summary_reports_release_rocm_without_downloading(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "llamacpp/rocm-lemonade")
        for body, expected in [("**ROCm Version**: 10.2.0a20261007", "10.2.0a20261007"), (None, "UNKNOWN")]:
            with self.subTest(body=body):
                release: updater.Release = {
                    "tag_name": "b1341",
                    "published_at": "new",
                    "prerelease": False,
                    "assets": [],
                    "body": body,
                }
                asset: updater.Asset = {"name": "rocm.zip", "browser_download_url": "https://example.test/rocm.zip"}
                hooks = updater.UpdateHooks(
                    get_release=lambda _tool, release=release, asset=asset: (release, asset),
                    http_get=forbidden,
                    run=forbidden,
                )
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    self.assertTrue(updater.process_tool(tool, Path("unused"), check_only=True, hooks=hooks))
                    self.assertIn(f"Latest ROCm: {expected}", output.getvalue())

    def test_installed_desktop_version_reads_the_packaged_manifest(self):
        tool = cfg.ToolSpec("coding_agent/demo", "Demo.exe", cfg.ReleaseType.DESKTOP)
        with CasePaths(__file__).temporary_directory() as folder:
            dest = Path(folder)
            (dest / "resources" / "app").mkdir(parents=True)
            (dest / "resources" / "app" / "package.json").write_text('{"version":"0.1.60"}', encoding="utf-8")
            self.assertEqual(other_updates.installed_desktop_version(tool, dest), "0.1.60")
            (dest / "resources" / "app" / "package.json").unlink()
            self.assertIsNone(other_updates.installed_desktop_version(tool, dest))

    def test_catalog_covers_installed_frameworks(self):
        """Strata and Command Code update inside their own apps, so this updater deliberately has no entry."""
        if not project_cfg.FRAMEWORKS_DIR.is_dir():
            self.skipTest("frameworks are not installed in this checkout")
        covered = {
            project_cfg.framework_install_dir(tool.name).relative_to(project_cfg.FRAMEWORKS_DIR).parts[0]
            for tool in cfg.TOOLS
        }
        installed = {path.name for path in project_cfg.FRAMEWORKS_DIR.iterdir() if path.is_dir()}
        self.assertFalse(installed - covered - SELF_UPDATING_ROOTS)
        self.assertEqual(
            {tool.name for tool in cfg.TOOLS if not tool.in_use},
            {
                "llamacpp/source",
                "coding_agent/littlecoder",
                "coding_agent/nanocoder",
                "coding_agent/ohmypi",
                "coding_agent/deepseek",
            },
        )

    def test_unused_tools_do_not_query_or_run(self):
        calls: list[str] = []

        def record_get(*_args, **_kwargs):
            calls.append("get")
            return {}

        def record_run(command, **_kwargs):
            calls.append(str(command))
            return FakeResult()

        hooks = updater.UpdateHooks(get_json=record_get, run=record_run)
        for tool in cfg.TOOLS:
            if not tool.in_use:
                updater.process_tool(tool, Path("unused"), check_only=False, hooks=hooks)
        self.assertEqual(calls, [])

    def test_unavailable_source_preserves_installation_and_reports_failure(self):
        tool = cfg.ToolSpec("benchmarks/missing-source", "", cfg.ReleaseType.SOURCE, repo="example/missing-source")
        response = http_response(status=404)

        def not_found(*_args, **_kwargs):
            raise requests.HTTPError("not found", response=response)

        run = FakeRun([])
        hooks = updater.UpdateHooks(get_json=not_found, run=run)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertFalse(updater.process_tool(tool, Path("unused"), check_only=False, hooks=hooks))
            self.assertIn("Upstream unavailable: example/missing-source", output.getvalue())
            self.assertIn("local installation is preserved", output.getvalue())
            self.assertEqual(run.calls, [])

    def test_running_installation_is_stopped_before_replacement(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            stopped: list[Path] = []
            hooks = updater.UpdateHooks(stop_installation=stopped.append, copy_tree=lambda _staged, _dest: None)
            updater.replace_installation(root / "staged", root / "tool", frameworks_dir=root, hooks=hooks)
            self.assertEqual(stopped, [root / "tool"])

    def test_a_failed_replacement_restores_the_previous_installation(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            tool = root / "tool"
            tool.mkdir()
            (tool / "old.exe").write_text("old", encoding="utf-8")
            staged = root / "staged"
            staged.mkdir()
            (staged / "new.exe").write_text("new", encoding="utf-8")

            def archive(path: Path, _root: Path) -> Path:
                target = root / "archived"
                shutil.move(str(path), str(target))
                return target

            def fail_copy(_staged: Path, _dest: Path) -> None:
                raise OSError("disk full")

            hooks = updater.UpdateHooks(stop_installation=lambda _dest: None, archive=archive, copy_tree=fail_copy)
            with self.assertRaises(OSError):
                updater.replace_installation(staged, tool, frameworks_dir=root, hooks=hooks)
            self.assertEqual((tool / "old.exe").read_text(encoding="utf-8"), "old")

    def test_rdna_build_and_patches_share_the_skipped_group(self):
        self.assertEqual(
            {tool.name for tool in cfg.rdna_tools()}, {"llamacpp/source", "llamacpp/additions/llama-cpp-rdna-boosts"}
        )
        patches = next(tool for tool in cfg.rdna_tools() if tool.name == "llamacpp/additions/llama-cpp-rdna-boosts")
        clone = next(tool for tool in cfg.rdna_tools() if tool.name == "llamacpp/source")
        self.assertEqual(patches.release_type, cfg.ReleaseType.PATCHES)
        self.assertTrue(patches.in_use)
        self.assertFalse(clone.in_use)

    def test_a_current_patch_set_is_not_downloaded(self):
        with CasePaths(__file__).temporary_directory() as folder:
            boosts = Path(folder) / "boosts"
            boosts.mkdir()
            (boosts / "release.json").write_text(json.dumps({"release": "v17-4f9dfa0e3-r321"}), encoding="utf-8")
            summary = updater.UpdateSummary()
            release: updater.Release = {
                "tag_name": "v17-4f9dfa0e3-r321",
                "published_at": "now",
                "prerelease": False,
                "assets": [{"name": "patches.tar.gz", "browser_download_url": "https://example.test/patches"}],
            }
            hooks = updater.UpdateHooks(get_json=FakeJson(release), http_get=forbidden, replace=forbidden)
            rdna_release.process_tool(rdna_release.TOOL, boosts, Path(folder), False, summary, hooks=hooks)
            self.assertEqual(summary.current, [rdna_release.TOOL.name])

    def test_the_release_tarball_and_its_metadata_are_installed_together(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            tree = root / "tree" / "patches"
            tree.mkdir(parents=True)
            (tree / "0000-a.patch").write_text("patch\n", encoding="utf-8")
            archive = Path(shutil.make_archive(str(root / "patches"), "gztar", root_dir=root / "tree"))
            metadata = root / "release.json"
            metadata.write_text(json.dumps({"release": "v17-4f9dfa0e3-r321", "base": "4f9dfa0e3"}), encoding="utf-8")
            release: updater.Release = {
                "tag_name": "v17-4f9dfa0e3-r321",
                "published_at": "now",
                "prerelease": False,
                "assets": [
                    {"name": "patches.tar.gz", "browser_download_url": "https://example.test/patches"},
                    {"name": "release.json", "browser_download_url": "https://example.test/release.json"},
                ],
            }
            responses = {
                "https://example.test/patches": archive.read_bytes(),
                "https://example.test/release.json": metadata.read_bytes(),
            }

            def get(url, **_kwargs):
                payload = responses[url]
                return type(
                    "Response",
                    (),
                    {"iter_content": lambda self, **_k: iter([payload]), "raise_for_status": lambda self: None},
                )()

            staged_dirs: list[Path] = []
            hooks = updater.UpdateHooks(http_get=get, replace=lambda staged, _dest: staged_dirs.append(staged))
            rdna_release.install(release, root / "installed", root, hooks=hooks)
            staged = staged_dirs[0]
            self.assertEqual(json.loads((staged / "release.json").read_text(encoding="utf-8"))["base"], "4f9dfa0e3")
            self.assertTrue((staged / "patches" / "0000-a.patch").is_file())

    def test_the_loom_catalog_takes_the_release_profile_assets_only(self):
        sdk = next(tool for tool in cfg.TOOLS if tool.name == "loom/sdk")
        serve = next(tool for tool in cfg.TOOLS if tool.name == "loom/serve")
        info = next(tool for tool in cfg.TOOLS if tool.name == "loom/tools")
        sdk_pattern, serve_pattern, info_pattern = (tool.asset_pattern or "" for tool in (sdk, serve, info))
        self.assertTrue(re.search(sdk_pattern, "hrx_loom-0.2.0-py3-none-win_amd64.whl"))
        for other in (
            "hrx_loom-0.2.0+debug-py3-none-win_amd64.whl",
            "hrx_loom-0.2.0+tracy-py3-none-win_amd64.whl",
            "hrx_loom-0.2.0+asan-py3-none-win_amd64.whl",
            "hrx_loom-0.2.0-py3-none-manylinux_2_39_x86_64.whl",
        ):
            self.assertFalse(re.search(sdk_pattern, other), other)
        self.assertTrue(re.search(serve_pattern, "loom-serve-0.2.0-win_amd64.zip"))
        self.assertTrue(re.search(info_pattern, "amdf-info-0.2.0-win_amd64.zip"))
        self.assertTrue(
            all(tool.category == "loom" and tool.in_use for tool in cfg.TOOLS if tool.name.startswith("loom/"))
        )

    def test_hrx_sources_update_while_local_work_stays_parked(self):
        """local HRX work is paused, but the checkouts still update so progress toward working shows."""
        tools = [tool for tool in cfg.TOOLS if tool.name.startswith("llamacpp/additions/hrx/")]
        self.assertEqual(len(tools), 3)
        self.assertTrue(all(tool.in_use for tool in tools))
        self.assertFalse(any(tool.deferred_reason for tool in tools))
        self.assertTrue(all(tool.rebuild_required for tool in tools))

    def test_an_incomplete_release_falls_back_to_the_last_one_with_the_asset(self):
        """a release is visible before all its assets upload, which is how the Vulkan check once failed."""
        tool = next(tool for tool in cfg.TOOLS if tool.name == "llamacpp/vulkan")
        releases = [
            {"tag_name": "b2", "published_at": "2026-12-01T00:00:00Z", "prerelease": True, "assets": []},
            {
                "tag_name": "b1",
                "published_at": "2026-11-01T00:00:00Z",
                "prerelease": True,
                "assets": [
                    {
                        "name": "llama-b1-bin-win-vulkan-x64.zip",
                        "browser_download_url": "https://example.test/llama-b1.zip",
                    }
                ],
            },
        ]
        release, asset = updater.get_release(tool, hooks=updater.UpdateHooks(get_json=FakeJson(releases)))
        self.assertEqual(release["tag_name"], "b1")
        self.assertEqual(asset["name"], "llama-b1-bin-win-vulkan-x64.zip")

    def test_a_gui_app_compares_the_release_recorded_at_install(self):
        """CodeCharta is an Electron app: running it for --version opens a window and times out."""
        tool = next(tool for tool in cfg.TOOLS if tool.name == "benchmarks/codecharta")
        self.assertTrue(tool.marker_version)
        with CasePaths(__file__).temporary_directory() as folder:
            dest = Path(folder)
            exe = dest / tool.exe
            exe.write_bytes(b"exe")
            release: updater.Release = {
                "tag_name": "vis-2.11.0",
                "published_at": "2026-11-10T15:24:28Z",
                "prerelease": False,
                "assets": [],
            }
            asset: updater.Asset = {
                "name": "codecharta-visualization-asset.zip",
                "browser_download_url": "https://example.test/codecharta.zip",
            }
            self.assertTrue(updater._needs_update(tool, release, asset, dest, exe))
            (dest / updater.MARKER_NAME).write_text(release["published_at"], encoding="utf-8")
            (dest / updater.ASSET_MARKER_NAME).write_text(asset["name"], encoding="utf-8")
            self.assertFalse(updater._needs_update(tool, release, asset, dest, exe))

    def test_a_release_inside_the_cooldown_window_is_deferred(self):
        """a release newer than cooldown_days does not count as an available update, whatever the marker says."""
        tool = next(tool for tool in cfg.TOOLS if tool.name == "benchmarks/codecharta")
        now = datetime.now(UTC)
        asset: updater.Asset = {
            "name": "codecharta-visualization-asset.zip",
            "browser_download_url": "https://example.test/codecharta.zip",
        }
        with CasePaths(__file__).temporary_directory() as folder:
            dest = Path(folder)
            exe = dest / tool.exe
            exe.write_bytes(b"exe")
            fresh: updater.Release = {
                "tag_name": "vis-2.11.0",
                "published_at": (now - timedelta(days=1)).isoformat(),
                "prerelease": False,
                "assets": [],
            }
            self.assertFalse(updater._needs_update(tool, fresh, asset, dest, exe))
            aged: updater.Release = {**fresh, "published_at": (now - timedelta(days=30)).isoformat()}
            self.assertTrue(updater._needs_update(tool, aged, asset, dest, exe))

    def _aged_entries(self, aged_days: int = 30) -> list[dict]:
        now = datetime.now(UTC)
        return [
            {"sha": "fresh-head", "commit": {"committer": {"date": (now - timedelta(days=1)).isoformat()}}},
            {"sha": "aged-head", "commit": {"committer": {"date": (now - timedelta(days=aged_days)).isoformat()}}},
        ]

    def test_a_snapshot_adopts_the_aged_commit_not_the_fresh_head(self):
        """branch-tracked cooldown: the snapshot target is the newest commit outside the window."""
        tool = next(tool for tool in cfg.TOOLS if tool.name == "benchmarks/aider-polyglot")
        replaced: list[object] = []
        hooks = updater.UpdateHooks(
            get_json=FakeJson(self._aged_entries()), replace=lambda *args: replaced.append(args)
        )
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            dest = root / "missing"
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertTrue(updater.process_snapshot(tool, dest, root, True, hooks=hooks))
            self.assertIn("aged-head", output.getvalue())
            self.assertEqual(replaced, [])
            dest.mkdir()
            (dest / "SOURCE.json").write_text(json.dumps({"commit": "aged-head"}), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertFalse(updater.process_snapshot(tool, dest, root, True, hooks=hooks))

    def test_a_source_behind_upstream_pulls_then_lands_on_the_aged_commit(self):
        """the pull fetches history, then the checkout settles on the commit outside the window."""
        tool = cfg.ToolSpec("example/src", "", cfg.ReleaseType.SOURCE, repo="example/src")
        run = FakeRun(
            [
                FakeResult(stdout="old\n"),
                FakeResult(returncode=1),
                FakeResult(stdout="0\n"),
                FakeResult(stdout=""),
                FakeResult(stdout=""),
                FakeResult(stdout=""),
            ]
        )
        hooks = updater.UpdateHooks(
            get_json=FakeJson(self._aged_entries()), run=run, check_output=lambda *_args, **_kwargs: "aged-head\n"
        )
        summary = updater.UpdateSummary()
        with CasePaths(__file__).temporary_directory() as folder, contextlib.redirect_stdout(io.StringIO()):
            updater.process_source(tool, Path(folder), False, summary=summary, hooks=hooks)
        checkouts = [call[0] for call in run.calls if "checkout" in call[0]]
        self.assertEqual(len(checkouts), 1)
        self.assertIn("aged-head", checkouts[0])
        self.assertTrue(any("pull" in call[0] for call in run.calls))
        self.assertTrue(summary.available)

    def test_a_fresh_npm_latest_is_deferred(self):
        """the registry time map gates the update the same way a release stamp does."""
        fresh = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        installed: list[object] = []

        def get(url, **_kwargs):
            if url.endswith("/latest"):
                return FakeJsonResponse({"version": "1.0.0"})
            return FakeJsonResponse({"time": {"1.0.0": fresh}})

        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            manifest = root / "node_modules" / "@earendil-works" / "pi-coding-agent" / "package.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps({"version": "0.84.1"}), encoding="utf-8")
            hooks = updater.UpdateHooks(http_get=get, install_package=lambda dest, spec: installed.append((dest, spec)))
            with contextlib.redirect_stdout(io.StringIO()):
                needed = other_updates.process_js_package(self.pi_tool, root, check_only=False, hooks=hooks)
        self.assertFalse(needed)
        self.assertEqual(installed, [])

    def test_a_fresh_desktop_feed_is_deferred_without_stopping_the_app(self):
        """a feed inside the window records current and never reaches the running check."""
        fresh = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        feed = self.feed_yaml + f"releaseDate: '{fresh}'\n"
        running_calls: list[Path] = []
        tool = self._desktop_tool()
        hooks = updater.UpdateHooks(
            http_get=lambda _url, **_kwargs: FakeTextResponse(feed),
            installed_version=lambda _tool, _dest: "0.2.1-rc.5",
            app_running=lambda dest: running_calls.append(dest) or False,
        )
        summary = updater.UpdateSummary()
        with CasePaths(__file__).temporary_directory() as folder, contextlib.redirect_stdout(io.StringIO()):
            other_updates.process_desktop(tool, Path(folder), False, summary, hooks=hooks)
        self.assertEqual(running_calls, [])
        self.assertEqual(summary.current, [tool.name])
        self.assertEqual(summary.available, [])

    def _fresh_patch_hooks(self) -> updater.UpdateHooks:
        fresh = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        release: updater.Release = {
            "tag_name": "v99",
            "published_at": fresh,
            "prerelease": False,
            "assets": [{"name": "patches.tar.gz", "browser_download_url": "https://example.test/p.tar.gz"}],
        }
        asset: updater.Asset = {"name": "patches.tar.gz", "browser_download_url": "https://example.test/p.tar.gz"}
        return updater.UpdateHooks(get_release=lambda _tool: (release, asset), http_get=forbidden)

    def test_a_fresh_patch_release_is_deferred(self):
        """the patch set follows the release gate. only an explicit allow_fresh build passes it."""
        summary = updater.UpdateSummary()
        with CasePaths(__file__).temporary_directory() as folder, contextlib.redirect_stdout(io.StringIO()):
            rdna_release.process_tool(
                rdna_release.TOOL, Path(folder), Path(folder), False, summary, hooks=self._fresh_patch_hooks()
            )
        self.assertEqual(summary.current, [rdna_release.TOOL.name])
        self.assertEqual(summary.available, [])

    def test_rdna_ensure_with_nothing_installed_fails_loud_when_deferred(self):
        """a build with no aged patch set at all stops and names the latest flag, instead of building patchless."""
        with (
            CasePaths(__file__).temporary_directory() as folder,
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaisesRegex(updater.UpdateError, "--latest"),
        ):
            rdna_release.ensure(Path(folder) / "boosts", Path(folder), hooks=self._fresh_patch_hooks())

    def test_a_fresh_whisper_release_is_deferred(self):
        """the native build waits out the window instead of compiling the newest tag."""
        fresh = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        payload = {"tag_name": "v1.0.0", "body": "", "published_at": fresh, "sha": "commit1"}
        tool = next(tool for tool in cfg.TOOLS if tool.name == "speech/asr/whispercpp/vulkan-build")
        with CasePaths(__file__).temporary_directory() as folder, contextlib.redirect_stdout(io.StringIO()):
            needed = whispercpp.process(tool, Path(folder), Path(folder), False, get_json=FakeJson(payload))
        self.assertFalse(needed)

    def test_the_gaiacpp_catalog_tracks_the_standalone_windows_zip(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "coding_agent/gaiacpp")
        self.assertEqual(tool.release_type, cfg.ReleaseType.DATE)
        self.assertEqual(tool.asset_pattern, r"^gaiacpp-windows-x64\.zip$")
        self.assertEqual(tool.exe, "gaiacpp.exe")
        self.assertTrue(tool.in_use)

    def test_the_loom_sdk_install_records_where_pip_put_the_console_script(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            asset: updater.Asset = {
                "name": "hrx_loom-0.2.0-py3-none-win_amd64.whl",
                "browser_download_url": "https://example.test/loom.whl",
            }

            def fake_install(command: list[str], **_kwargs: Any) -> FakeResult:
                target = Path(command[command.index("--target") + 1])
                (target / "loom").mkdir(parents=True)
                (target / "loom" / "__init__.py").write_text("", encoding="utf-8")
                (target / "Scripts").mkdir()
                (target / "Scripts" / "loom-serve.exe").write_bytes(b"exe")
                return FakeResult(returncode=0)

            class WheelResponse:
                def raise_for_status(self) -> None:
                    return None

                def iter_content(self, chunk_size: int = 0):
                    yield b"wheel"

            staged_dirs: list[Path] = []
            hooks = updater.UpdateHooks(
                which=lambda _name: "uv",
                http_get=lambda *_args, **_kwargs: WheelResponse(),
                run=fake_install,
                replace=lambda staged, _dest: staged_dirs.append(staged),
            )
            loom_updates.install_sdk(asset, root / "sdk", root, "loom/__init__.py", hooks=hooks)
            marker = json.loads((staged_dirs[0] / "INSTALL.json").read_text(encoding="utf-8"))
            self.assertEqual(marker["console_script"], "Scripts/loom-serve.exe")

    def test_benchmark_catalog_is_grouped_under_frameworks_benchmarks(self):
        """a parked row is dropped before --only, so nothing here may be parked or it cannot install."""
        tools = cfg.benchmark_tools()
        self.assertEqual(
            {tool.name for tool in tools},
            {
                "benchmarks/aider-polyglot",
                "benchmarks/speed-bench",
                "benchmarks/club-rdna16",
                "benchmarks/jscpd",
                "benchmarks/codecharta",
                "benchmarks/typescript",
            },
        )
        self.assertEqual({tool.name for tool in tools if not tool.in_use}, set())

    def test_aider_polyglot_is_a_snapshot(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "benchmarks/aider-polyglot")
        self.assertEqual(tool.release_type, cfg.ReleaseType.SNAPSHOT)

    def test_snapshot_check_only_does_not_download_or_replace(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "benchmarks/aider-polyglot")
        fetched = FakeJson({"sha": "new"})
        replaced: list[object] = []
        hooks = updater.UpdateHooks(get_json=fetched, http_get=forbidden, replace=lambda *args: replaced.append(args))
        with CasePaths(__file__).temporary_directory() as folder:
            updater.process_snapshot(tool, Path(folder) / "missing", Path(folder), check_only=True, hooks=hooks)
            self.assertEqual(len(fetched.calls), 1)
            self.assertEqual(replaced, [])

    def test_nested_sccache_release_preserves_sibling_cache(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            destination = root / "sccache/bin"
            destination.mkdir(parents=True)
            cache = root / "sccache/cache"
            cache.mkdir()
            (cache / "data").write_bytes(b"keep")
            content = io.BytesIO()
            with zipfile.ZipFile(content, "w") as archive:
                archive.writestr("sccache-version/sccache.exe", b"new")
            response = http_response(content.getvalue())
            scratch = root / "scratch"
            scratch.mkdir()
            hooks = updater.UpdateHooks(http_get=lambda *_args, **_kwargs: response)
            updater.update_tool(
                {"name": "sccache.zip", "browser_download_url": "https://example.test/sccache.zip"},
                destination,
                scratch,
                "sccache.exe",
                hooks=hooks,
                frameworks_dir=root,
                base_dir=root,
            )
            self.assertEqual((destination / "sccache.exe").read_bytes(), b"new")
            self.assertEqual((cache / "data").read_bytes(), b"keep")

    def test_merge_and_build_only_sources_are_reported_separately(self):
        """rdna carries local patches, so upstream changes need a merge. The rest only have to.

        be recompiled after an update, which is why they
        report the source kind plus build.
        """
        self.assertEqual([tool.name for tool in cfg.TOOLS if tool.manual_merge], ["llamacpp/source"])
        self.assertEqual(
            [tool.name for tool in cfg.TOOLS if tool.rebuild_required],
            [
                "llamacpp/additions/hrx/llama.cpp",
                "llamacpp/additions/hrx/hrx-system",
                "llamacpp/additions/hrx/rocm-systems",
                "llamacpp/source",
                "avalon",
            ],
        )
        self.assertEqual(
            {cfg.update_kind(tool) for tool in cfg.TOOLS if tool.rebuild_required}, {"git fast-forward + build"}
        )
        audio = next(tool for tool in cfg.TOOLS if tool.name == "speech/both/audiocpp/vulkan")
        self.assertEqual(audio.release_type, cfg.ReleaseType.DATE)
        self.assertEqual(audio.install_subdir, "")
        self.assertEqual(project_cfg.AUDIOCPP_VULKAN_BIN_DIR, project_cfg.AUDIOCPP_VULKAN_DIR)

    def test_kobold_launcher_version_is_read_from_unpacked_tree(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "koboldcpp")
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            exe = root / tool.exe
            exe.write_bytes(b"exe")
            hooks = updater.UpdateHooks(
                run=FakeRun([FakeResult(stdout="Augmenting PYD directory...\n1.122.1\n")]),
                version_cache=root / "versions.json",
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(updater.get_local_version(tool, exe, hooks=hooks), "v1.122.1")

    def test_an_unchanged_exe_reuses_its_cached_version(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "koboldcpp")
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            exe = root / tool.exe
            exe.write_bytes(b"exe")
            run = FakeRun([FakeResult(stdout="1.122.1\n")])
            hooks = updater.UpdateHooks(run=run, version_cache=root / "versions.json")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(updater.get_local_version(tool, exe, hooks=hooks), "v1.122.1")
                self.assertEqual(updater.get_local_version(tool, exe, hooks=hooks), "v1.122.1")
            self.assertEqual(len(run.calls), 1)

    def test_npm_check_only_reads_framework_manifest(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            manifest = root / "node_modules" / "@earendil-works" / "pi-coding-agent" / "package.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps({"version": "0.84.1"}), encoding="utf-8")
            run = FakeRun([])
            hooks = updater.UpdateHooks(
                http_get=lambda *_args, **_kwargs: FakeJsonResponse({"version": "1.0.0"}), run=run
            )
            with contextlib.redirect_stdout(io.StringIO()) as output:
                other_updates.process_js_package(self.pi_tool, root, check_only=True, hooks=hooks)
                self.assertEqual(run.calls, [])
                self.assertIn("UPDATE AVAILABLE", output.getvalue())
                self.assertEqual(json.loads(manifest.read_text(encoding="utf-8"))["version"], "0.84.1")

    def test_npm_update_uses_framework_prefix_and_exact_version(self):
        installed: list[tuple[Path, str]] = []
        hooks = updater.UpdateHooks(
            http_get=lambda *_args, **_kwargs: FakeJsonResponse({"version": "1.0.0"}),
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
        self.assertEqual(len(calls), sum(tool.in_use for tool in cfg.TOOLS) - 1)
        self.assertTrue(all(check_only for _name, check_only in calls))

    def test_main_reports_failed_update_and_still_checks_remaining_tools(self):
        calls: list[str] = []
        total = sum(tool.in_use for tool in cfg.TOOLS)

        def process(tool: cfg.ToolSpec, _folder: Path, _check_only: bool, summary=None):
            calls.append(tool.name)
            return len(calls) != 1

        with CasePaths(__file__).temporary_directory() as folder, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(entry.main(["--check-only"], runtime=self._update_runtime(folder, process)), 1)
        self.assertEqual(len(calls), total)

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
