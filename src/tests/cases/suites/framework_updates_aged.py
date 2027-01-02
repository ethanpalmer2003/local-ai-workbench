"""Aged-adoption gates: every update kind defers or lands outside its cooldown window."""

import contextlib
import io
import json
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.config import project_config as project_cfg
from src.download.frameworks import framework_catalog as cfg
from src.download.frameworks import update_shared as updater
from src.download.frameworks.llamacpp import rdna_release
from src.download.frameworks.llamacpp import updates as llamacpp_updates
from src.download.frameworks.shared import other_updates
from src.download.frameworks.speech.asr import whispercpp
from src.tests.cases.suites.framework_updates_sources import FakeJsonResponse, forbidden
from src.tests.shared.framework_update_fixtures import FakeJson, FakeResult, FakeRun
from src.tests.shared.paths import CasePaths


class FrameworkUpdateAged(unittest.TestCase):
    pi_tool = next(tool for tool in cfg.TOOLS if tool.package == "@earendil-works/pi-coding-agent")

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

    def test_a_newer_local_release_is_not_downgraded_to_the_aged_release(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "benchmarks/codecharta")
        now = datetime.now(UTC)
        with CasePaths(__file__).temporary_directory() as folder:
            dest = Path(folder)
            exe = dest / tool.exe
            exe.write_bytes(b"exe")
            asset: updater.Asset = {
                "name": "codecharta-visualization-asset.zip",
                "browser_download_url": "https://example.test/codecharta.zip",
            }
            release: updater.Release = {
                "tag_name": "vis-2.11.0",
                "published_at": (now - timedelta(days=30)).isoformat(),
                "prerelease": False,
                "assets": [],
            }
            (dest / updater.MARKER_NAME).write_text((now - timedelta(days=1)).isoformat(), encoding="utf-8")
            (dest / updater.ASSET_MARKER_NAME).write_text(asset["name"], encoding="utf-8")
            self.assertFalse(updater._needs_update(tool, release, asset, dest, exe))

    def test_a_release_list_adopts_the_newest_release_outside_the_cooldown(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "llamacpp/vulkan")
        now = datetime.now(UTC)
        releases = [
            {
                "tag_name": "b2",
                "published_at": (now - timedelta(hours=1)).isoformat(),
                "prerelease": True,
                "assets": [{"name": "llama-b2-bin-win-vulkan-x64.zip", "browser_download_url": "https://x/b2"}],
            },
            {
                "tag_name": "b1",
                "published_at": (now - timedelta(days=5)).isoformat(),
                "prerelease": True,
                "assets": [
                    {"name": "llama-b1-bin-ubuntu-vulkan-x64.tar.gz", "browser_download_url": "https://x/b1-linux"},
                    {"name": "llama-b1-bin-win-vulkan-x64.zip", "browser_download_url": "https://x/b1"},
                ],
            },
        ]
        from src.shared.platform import api as platform_api

        release, asset = updater.get_release(tool, hooks=updater.UpdateHooks(get_json=FakeJson(releases)))
        expected = (
            "llama-b1-bin-ubuntu-vulkan-x64.tar.gz"
            if platform_api.TARGET == "linux"
            else "llama-b1-bin-win-vulkan-x64.zip"
        )
        self.assertEqual((release["tag_name"], asset["name"]), ("b1", expected))

    def test_a_release_list_pages_past_a_fresh_first_page_to_an_aged_release(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "llamacpp/vulkan")
        now = datetime.now(UTC)
        fresh_assets = [
            {"name": "llama-b2000-bin-ubuntu-vulkan-x64.tar.gz", "browser_download_url": "https://x/linux"},
            {"name": "llama-b2000-bin-win-vulkan-x64.zip", "browser_download_url": "https://x/win"},
        ]
        first_page = [
            {
                "tag_name": f"b{2000 - index}",
                "published_at": (now - timedelta(hours=1)).isoformat(),
                "prerelease": True,
                "assets": fresh_assets,
            }
            for index in range(100)
        ]
        aged_assets = [
            {"name": "llama-b900-bin-ubuntu-vulkan-x64.tar.gz", "browser_download_url": "https://x/old-linux"},
            {"name": "llama-b900-bin-win-vulkan-x64.zip", "browser_download_url": "https://x/old-win"},
        ]
        second_page = [
            {
                "tag_name": "b900",
                "published_at": (now - timedelta(days=5)).isoformat(),
                "prerelease": True,
                "assets": aged_assets,
            }
        ]
        pages: list[str] = []

        def get_json(_url: str, params: dict[str, str] | None = None, **_kwargs: object) -> object:
            page = (params or {}).get("page", "1")
            pages.append(page)
            return first_page if page == "1" else second_page

        release, _asset = updater.get_release(tool, hooks=updater.UpdateHooks(get_json=get_json))
        self.assertEqual(release["tag_name"], "b900")
        self.assertEqual(pages, ["1", "2"])

    def test_linux_release_asset_pattern_falls_back_from_26_04_to_24_04(self):
        from src.download.frameworks.update_types import ReleaseType, ToolSpec

        tool = ToolSpec(
            "sdcpp/vulkan",
            "sd-cli",
            ReleaseType.DATE,
            repo="leejet/stable-diffusion.cpp",
            asset_pattern=r"^sd-master-.*-bin-Linux-Ubuntu-26\.04-x86_64-vulkan\.zip$",
            asset_pattern_fallbacks=(r"^sd-master-.*-bin-Linux-Ubuntu-24\.04-x86_64-vulkan\.zip$",),
        )
        now = datetime.now(UTC)
        release_2404 = "sd-master-400a530-bin-Linux-Ubuntu-24.04-x86_64-vulkan.zip"
        release_2604 = "sd-master-400a530-bin-Linux-Ubuntu-26.04-x86_64-vulkan.zip"
        releases = [
            {
                "tag_name": "master-1352-400a530",
                "published_at": (now - timedelta(days=5)).isoformat(),
                "prerelease": False,
                "assets": [{"name": release_2404, "browser_download_url": "https://example.test/2404"}],
            }
        ]
        hooks = updater.UpdateHooks(get_json=FakeJson(releases))
        _release, asset = updater.get_release(tool, hooks=hooks)
        self.assertEqual(asset["name"], release_2404)
        releases[0]["assets"].insert(0, {"name": release_2604, "browser_download_url": "https://example.test/2604"})
        _release, asset = updater.get_release(tool, hooks=updater.UpdateHooks(get_json=FakeJson(releases)))
        self.assertEqual(asset["name"], release_2604)

    def test_linux_release_prefers_a_newer_release_with_fallback_asset(self):
        from src.download.frameworks.update_types import ReleaseType, ToolSpec

        tool = ToolSpec(
            "sdcpp/vulkan",
            "sd-cli",
            ReleaseType.DATE,
            repo="leejet/stable-diffusion.cpp",
            asset_pattern=r"^sd-master-.*-bin-Linux-Ubuntu-26\.04-x86_64-vulkan\.zip$",
            asset_pattern_fallbacks=(r"^sd-master-.*-bin-Linux-Ubuntu-24\.04-x86_64-vulkan\.zip$",),
        )
        now = datetime.now(UTC)
        releases = [
            {
                "tag_name": "master-1352-400a530",
                "published_at": (now - timedelta(days=4)).isoformat(),
                "prerelease": False,
                "assets": [
                    {
                        "name": "sd-master-400a530-bin-Linux-Ubuntu-24.04-x86_64-vulkan.zip",
                        "browser_download_url": "https://example.test/2404",
                    }
                ],
            },
            {
                "tag_name": "master-1213-4e1f8e1",
                "published_at": (now - timedelta(days=20)).isoformat(),
                "prerelease": False,
                "assets": [
                    {
                        "name": "sd-master-4e1f8e1-bin-Linux-Ubuntu-26.04-x86_64-vulkan.zip",
                        "browser_download_url": "https://example.test/2604",
                    }
                ],
            },
        ]
        release, asset = updater.get_release(tool, hooks=updater.UpdateHooks(get_json=FakeJson(releases)))
        self.assertEqual(release["tag_name"], "master-1352-400a530")
        self.assertIn("Ubuntu-24.04", asset["name"])

    def test_whisper_skips_a_fresh_release_for_an_aged_one(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "speech/asr/whispercpp/vulkan-build")
        now = datetime.now(UTC)
        fresh = {
            "tag_name": "v1.9.6",
            "published_at": (now - timedelta(days=1)).isoformat(),
            "prerelease": False,
            "body": "Nightly build: [b5455](https://github.com/ggml-org/whisper.cpp/releases/tag/b5455)",
            "assets": [],
        }
        aged = {
            "tag_name": "v1.9.5",
            "published_at": (now - timedelta(days=30)).isoformat(),
            "prerelease": False,
            "body": "Nightly build: [b5454](https://github.com/ggml-org/whisper.cpp/releases/tag/b5454)",
            "assets": [],
        }
        self.assertEqual(whispercpp._latest_source_tag(tool, get_json=FakeJson([fresh, aged])), "b5454")

    def test_stable_llamacpp_falls_back_from_a_fresh_stable_release(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "llamacpp/vulkan-stable")
        now = datetime.now(UTC)
        fresh: dict[str, object] = {
            "tag_name": "v1.4.0",
            "published_at": (now - timedelta(days=1)).isoformat(),
            "prerelease": False,
            "body": "**Nightly build:** [b14000](https://github.com/ggml-org/llama.cpp/releases/tag/b14000)",
            "assets": [],
        }
        aged: dict[str, object] = {
            "tag_name": "v1.2.0",
            "published_at": (now - timedelta(days=30)).isoformat(),
            "prerelease": False,
            "body": "**Nightly build:** [b13368](https://github.com/ggml-org/llama.cpp/releases/tag/b13368)",
            "assets": [],
        }
        nightly: dict[str, object] = {
            "tag_name": "b13368",
            "published_at": (now - timedelta(days=30)).isoformat(),
            "prerelease": True,
            "assets": [
                {"name": "llama-b13368-bin-ubuntu-vulkan-x64.tar.gz", "browser_download_url": "https://x/linux"},
                {"name": "llama-b13368-bin-win-vulkan-x64.zip", "browser_download_url": "https://x/win"},
            ],
        }
        calls: list[str] = []

        def get_json(url: str, *_args: object, **_kwargs: object) -> object:
            calls.append(url)
            if url.endswith("/releases"):
                return [fresh, aged]
            if url.endswith("/releases/tags/b13368"):
                return nightly
            raise AssertionError(url)

        release, asset = llamacpp_updates.stable_release(tool, updater.UpdateHooks(get_json=get_json))
        self.assertEqual(release["tag_name"], "v1.2.0")
        self.assertIn("b13368", asset["name"])
        self.assertNotIn("b14000", " ".join(calls))

    def _aged_entries(self, aged_days: int = 30) -> list[dict[str, Any]]:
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

    def _run_source_behind(self, run: FakeRun) -> updater.UpdateSummary:
        tool = cfg.ToolSpec("benchmarks/example-src", "", cfg.ReleaseType.SOURCE, repo="example/src")
        hooks = updater.UpdateHooks(
            get_json=FakeJson(self._aged_entries()), run=run, check_output=lambda *_args, **_kwargs: "aged-head\n"
        )
        summary = updater.UpdateSummary()
        with CasePaths(__file__).temporary_directory() as folder, contextlib.redirect_stdout(io.StringIO()):
            updater.process_source(tool, Path(folder), False, summary=summary, hooks=hooks)
        return summary

    def test_a_source_behind_upstream_pulls_then_lands_on_the_aged_commit(self):
        """the pull fetches history, then the checkout settles on the commit outside the window."""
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
        summary = self._run_source_behind(run)
        checkouts = [call[0] for call in run.calls if "checkout" in call[0]]
        self.assertEqual(len(checkouts), 1)
        self.assertIn("aged-head", checkouts[0])
        self.assertIn("-B", checkouts[0])
        self.assertTrue(any("pull" in call[0] for call in run.calls))
        self.assertTrue(summary.available)

    def test_a_missing_aged_commit_is_fetched_before_checkout_in_a_shallow_clone(self):
        run = FakeRun(
            [
                FakeResult(stdout="old\n"),
                FakeResult(returncode=128),
                FakeResult(stdout="0\n"),
                FakeResult(stdout=""),
                FakeResult(stdout=""),
                FakeResult(returncode=1),
                FakeResult(stdout=""),
                FakeResult(stdout=""),
            ]
        )
        self._run_source_behind(run)
        fetches = [call[0] for call in run.calls if "fetch" in call[0]]
        checkouts = [call[0] for call in run.calls if "checkout" in call[0]]
        self.assertEqual(len(fetches), 1)
        self.assertIn("aged-head", fetches[0])
        self.assertEqual(len(checkouts), 1)
        self.assertIn("aged-head", checkouts[0])

    def _process_uv_tool(self, version: str, age: timedelta, results: list[FakeResult]):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "tools/graphifyy")
        stamp = (datetime.now(UTC) - age).isoformat()
        payload: dict[str, object] = {
            "info": {"version": version},
            "releases": {version: [{"upload_time_iso_8601": stamp}]},
        }
        run = FakeRun(results)
        summary = updater.UpdateSummary()
        with CasePaths(__file__).temporary_directory() as folder, contextlib.redirect_stdout(io.StringIO()):
            other_updates.process_uv_tool(
                tool,
                Path(folder),
                Path(folder),
                False,
                summary,
                runner=run,
                get=lambda *_args, **_kwargs: FakeJsonResponse(payload),
            )
        return tool, run, summary

    def test_a_fresh_uv_tool_release_is_deferred(self):
        tool, run, summary = self._process_uv_tool(
            "0.9.133", timedelta(days=1), [FakeResult(stdout="graphifyy v0.9.112\n- graphify\n")]
        )
        self.assertEqual(len(run.calls), 1)
        self.assertEqual(summary.available, [])
        self.assertTrue(summary.current[0].startswith(tool.name))

    def test_an_aged_uv_tool_release_upgrades_with_the_cutoff(self):
        tool, run, summary = self._process_uv_tool(
            "0.9.132",
            timedelta(days=30),
            [FakeResult(stdout="graphifyy v0.9.112\n- graphify\n"), FakeResult(stdout="Updated graphifyy")],
        )
        self.assertEqual(summary.available, [updater.tool_label(tool)])
        command = run.calls[1][0]
        self.assertEqual(command[1:5], ["tool", "upgrade", "graphifyy", "--exclude-newer"])
        self.assertEqual(Path(command[0]).name.lower(), project_cfg.exe_name("uv").lower())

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
