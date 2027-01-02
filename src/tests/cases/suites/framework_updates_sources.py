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
from typing import Any, cast

import requests

from src.config import project_config as project_cfg
from src.config.shared import framework_taxonomy as taxonomy
from src.download.frameworks import framework_catalog as cfg
from src.download.frameworks import update_shared as updater
from src.download.frameworks.llamacpp import rdna_release
from src.download.frameworks.loom import updates as loom_updates
from src.download.frameworks.shared import other_updates
from src.tests.shared.framework_update_fixtures import FakeJson, FakeResult, FakeRun
from src.tests.shared.http_fixtures import http_response
from src.tests.shared.paths import CasePaths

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
        "path: https://example.test/demo-0.2.2-rc.1-win-x64.exe\n"
        "sha512: abc\n"
        "files:\n"
        "  - url: https://example.test/demo-0.2.2-rc.1-win-x64.exe\n"
        "    sha512: abc\n"
        "    size: 293425336\n"
    )

    def _comfyui_tool(self):
        return next(tool for tool in cfg.TOOLS if tool.name == "comfyui/rocm")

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

    def test_download_asset_creates_a_missing_cache_directory(self):
        asset: updater.Asset = {"name": "app.exe", "browser_download_url": "https://example.test/app.exe"}
        hooks = updater.UpdateHooks(http_get=lambda *_args, **_kwargs: http_response(b"installer"))
        with CasePaths(__file__).temporary_directory() as folder:
            target = Path(folder) / "cache" / "desktop"
            downloaded = updater.download_asset(asset, target, hooks=hooks)
            self.assertEqual(downloaded.read_bytes(), b"installer")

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

    def test_desktop_version_file_and_custom_installer_args(self):
        tool = cfg.ToolSpec(
            "coding_agent/demo",
            "Demo.exe",
            cfg.ReleaseType.DESKTOP,
            feed="https://example.test/feed",
            version_file="version.txt",
            installer_args=("--silent", "--dir", "{dest}"),
        )
        installer = Path("C:/cache/installer.exe")
        run = FakeRun([FakeResult(returncode=0)])
        hooks = updater.UpdateHooks(
            http_get=lambda _url, **_kwargs: FakeTextResponse(self.feed_yaml),
            download_installer=lambda _tool, _details: installer,
            installed_version=lambda _tool, _dest: "0.2.2-rc.1",
            run=run,
        )
        with CasePaths(__file__).temporary_directory() as folder:
            dest = Path(folder)
            (dest / "version.txt").write_text("0.2.1\n", encoding="utf-8")
            self.assertEqual(other_updates.installed_desktop_version(tool, dest), "0.2.1")
            with contextlib.redirect_stdout(io.StringIO()):
                other_updates.install_desktop(tool, dest, "0.2.2-rc.1", hooks=hooks)
        self.assertEqual(run.calls[0][0], [str(installer), "--silent", "--dir", str(dest)])

    def test_codex_installer_copies_the_direct_executable(self):
        asset: updater.Asset = {
            "name": "codex-x86_64-pc-windows-msvc.exe",
            "browser_download_url": "https://example.test/codex.exe",
        }
        replaced: list[tuple[Path, Path]] = []
        hooks = updater.UpdateHooks(
            http_get=lambda *_args, **_kwargs: http_response(b"codex-binary"),
            replace=lambda staged, destination: replaced.append((staged, destination)),
        )
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            destination = root / "codex"
            other_updates.install_codex(asset, destination, root, "codex.exe", hooks=hooks)
            self.assertEqual(len(replaced), 1)
            self.assertEqual((replaced[0][0] / "codex.exe").read_bytes(), b"codex-binary")
            self.assertEqual(replaced[0][1], destination)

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
        from src.shared.platform import api as platform_api

        expected_inactive = {
            "llamacpp/source",
            "rustingstrata",
            "avalon",
            "hrx/llama.cpp",
            "hrx/hrx-system",
            "hrx/rocm-systems",
            "loom/sdk",
            "loom/serve",
            "loom/tools",
            "speech/asr/nemo-speechcpp/vulkan",
            "speech/asr/parakeetcpp/cpu-stream",
        }
        if platform_api.TARGET == "linux":
            expected_inactive |= {
                "speech/both/audiocpp/additions/espeak-ng",
                "speech/both/audiocpp/additions/mecab",
                "lemonade_server",
                "comfyui/rocm",
            }
        self.assertEqual({tool.name for tool in cfg.TOOLS if not tool.in_use}, expected_inactive)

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
        from src.shared.platform import api as platform_api

        sdk_pattern, serve_pattern, info_pattern = (tool.asset_pattern or "" for tool in (sdk, serve, info))
        linux = platform_api.TARGET == "linux"
        sdk_good = (
            "hrx_loom-0.2.0-py3-none-manylinux_2_39_x86_64.whl" if linux else "hrx_loom-0.2.0-py3-none-win_amd64.whl"
        )
        self.assertTrue(re.search(sdk_pattern, sdk_good))
        other_platform = (
            "hrx_loom-0.2.0-py3-none-win_amd64.whl" if linux else "hrx_loom-0.2.0-py3-none-manylinux_2_39_x86_64.whl"
        )
        for other in (
            sdk_good.replace("0.2.0", "0.2.0+debug"),
            sdk_good.replace("0.2.0", "0.2.0+tracy"),
            sdk_good.replace("0.2.0", "0.2.0+asan"),
            other_platform,
        ):
            self.assertFalse(re.search(sdk_pattern, other), other)
        suffix = "manylinux_2_39_x86_64" if linux else "win_amd64"
        self.assertTrue(re.search(serve_pattern, f"loom-serve-0.2.0-{suffix}.zip"))
        self.assertTrue(re.search(info_pattern, f"amdf-info-0.2.0-{suffix}.zip"))
        loom_tools = [tool for tool in cfg.TOOLS if tool.name.startswith("loom/")]
        self.assertTrue(all(taxonomy.tool_groups(tool.name) == taxonomy.LLM_PURPOSES for tool in loom_tools))
        self.assertTrue(all(not tool.in_use for tool in loom_tools))
        self.assertTrue(all("No Loom Qwen4" in (tool.deferred_reason or "") for tool in loom_tools))

    def test_hrx_windows_source_rows_are_retired(self):
        """Windows HRX source build is inactive. HRX stays available as a Linux-only experiment."""
        tools = [tool for tool in cfg.TOOLS if tool.name.startswith("hrx/")]
        self.assertEqual(len(tools), 3)
        self.assertTrue(all(not tool.in_use for tool in tools))
        self.assertTrue(all(tool.deferred_reason for tool in tools))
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
                        "name": "llama-b1-bin-ubuntu-vulkan-x64.tar.gz",
                        "browser_download_url": "https://example.test/llama-b1-linux.tar.gz",
                    },
                    {
                        "name": "llama-b1-bin-win-vulkan-x64.zip",
                        "browser_download_url": "https://example.test/llama-b1.zip",
                    },
                ],
            },
        ]
        from src.shared.platform import api as platform_api

        release, asset = updater.get_release(tool, hooks=updater.UpdateHooks(get_json=FakeJson(releases)))
        self.assertEqual(release["tag_name"], "b1")
        expected = (
            "llama-b1-bin-ubuntu-vulkan-x64.tar.gz"
            if platform_api.TARGET == "linux"
            else "llama-b1-bin-win-vulkan-x64.zip"
        )
        self.assertEqual(asset["name"], expected)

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
                script_name = project_cfg.exe_name("loom-serve")
                (target / "Scripts").mkdir()
                (target / "Scripts" / script_name).write_bytes(b"exe")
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
            self.assertEqual(marker["console_script"], f"Scripts/{project_cfg.exe_name('loom-serve')}")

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

    def test_active_harnesses_track_github_updates(self):
        oppi = next(tool for tool in cfg.TOOLS if tool.name == "coding_agent/oppi")
        self.assertEqual(
            (oppi.repo, oppi.release_type, oppi.in_use), ("huggingface/oppi", cfg.ReleaseType.SNAPSHOT, True)
        )
        codex = next(tool for tool in cfg.TOOLS if tool.name == "coding_agent/codex")
        self.assertEqual(
            (codex.repo, codex.release_type, codex.version_prefix, codex.cooldown_days),
            ("openai/codex", cfg.ReleaseType.RELEASE, "rust-v", 3),
        )
        self.assertTrue(codex.asset_pattern)
        freehand = next(tool for tool in cfg.TOOLS if tool.name == "coding_agent/freehand")
        self.assertEqual(
            (freehand.repo, freehand.branch, freehand.release_type, freehand.rebuild_required, freehand.in_use),
            ("microsoft/FreeHand", "main", cfg.ReleaseType.SOURCE, True, True),
        )
        rusting = next(tool for tool in cfg.TOOLS if tool.name == "rustingstrata")
        self.assertEqual(
            (rusting.repo, rusting.release_type, rusting.in_use),
            ("RustingStudio/RustingStrata", cfg.ReleaseType.RELEASE, False),
        )
        self.assertEqual(rusting.deferred_reason, "worse performance than PolyStrata and Strata on this host")
        self.assertTrue(rusting.asset_pattern)
        uv_tools = {tool.name for tool in cfg.TOOLS if tool.release_type == cfg.ReleaseType.UV_TOOL}
        self.assertEqual(uv_tools, {"tools/codebase-memory-mcp", "tools/graphifyy", "tools/open-webui"})
        graphify = next(tool for tool in cfg.TOOLS if tool.name == "tools/graphifyy")
        self.assertEqual(
            (graphify.package, graphify.extras, graphify.cooldown_days), ("graphifyy", ("mcp", "openai"), 3)
        )

    def test_snapshot_check_only_does_not_download_or_replace(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "benchmarks/aider-polyglot")
        fetched = FakeJson({"sha": "new"})
        replaced: list[object] = []
        hooks = updater.UpdateHooks(get_json=fetched, http_get=forbidden, replace=lambda *args: replaced.append(args))
        with CasePaths(__file__).temporary_directory() as folder:
            updater.process_snapshot(tool, Path(folder) / "missing", Path(folder), check_only=True, hooks=hooks)
            self.assertEqual(len(fetched.calls), 1)
            self.assertEqual(replaced, [])

    def test_a_folder_snapshot_uses_one_sparse_clone_and_stages_its_subtree(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "benchmarks/speed-bench")
        now = datetime.now(UTC)
        entries = [{"sha": "commit123", "commit": {"committer": {"date": (now - timedelta(days=30)).isoformat()}}}]
        replaced: list[tuple[Path, Path]] = []
        calls: list[list[str]] = []

        def run(command, **_kwargs):
            calls.append(command)
            if "clone" in command:
                clone = Path(command[-1])
                source = clone / tool.source_path
                source.mkdir(parents=True)
                (source / "speed_bench.py").write_bytes(b"script")
                (clone / "other.txt").write_bytes(b"ignored")
            return FakeResult(returncode=0)

        def replace(staged: Path, destination: Path) -> None:
            replaced.append((staged, destination))

        hooks = updater.UpdateHooks(get_json=FakeJson(entries), run=run, replace=replace)
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            tmp = root / "tmp"
            tmp.mkdir()
            self.assertTrue(updater.process_snapshot(tool, root / "missing", tmp, False, hooks=hooks))
            self.assertEqual(len([call for call in calls if "clone" in call]), 1)
            clone_call = next(call for call in calls if "clone" in call)
            self.assertIn("--filter=blob:none", clone_call)
            sparse = next(call for call in calls if "sparse-checkout" in call)
            self.assertIn(tool.source_path, sparse)
            self.assertTrue(any("fetch" in call for call in calls))
            staged, _dest = replaced[0]
            self.assertEqual((staged / "speed_bench.py").read_bytes(), b"script")
            self.assertFalse((staged / "other.txt").exists())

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
                "hrx/llama.cpp",
                "hrx/hrx-system",
                "hrx/rocm-systems",
                "llamacpp/source",
                "avalon",
                "coding_agent/freehand",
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

    def test_lemonade_msi_extracts_the_component_folder(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            frameworks = root / "frameworks"
            target = frameworks / "llm" / "lemonade_server"
            target.mkdir(parents=True)
            msi = root / "lemonade.msi"
            msi.write_bytes(b"msi")
            replaced = []
            tool = next(tool for tool in cfg.TOOLS if tool.name == "lemonade_server")

            def run(command, **_kwargs):
                install_dir = Path(next(arg.split("=", 1)[1] for arg in command if arg.startswith("TARGETDIR=")))
                staged = install_dir / "LocalApp" / "lemonade_server"
                (staged / "bin").mkdir(parents=True)
                (staged / tool.exe).write_bytes(b"cli")
                (staged / "bin" / project_cfg.exe_name("LemonadeServer")).write_bytes(b"server")
                return FakeResult(returncode=0)

            other_updates.install_lemonade(
                {"name": "lemonade.msi", "browser_download_url": "https://example.test/lemonade.msi"},
                target,
                root / "temp",
                tool.exe,
                download=lambda _asset, _folder: msi,
                runner=cast(Any, run),
                replace=lambda staged, destination: replaced.append((staged.name, destination)),
                frameworks_dir=frameworks,
                base_dir=root,
            )
            self.assertEqual(replaced, [("lemonade_server", target)])

    def test_lemonade_is_a_windows_release_row_at_a_github_msi(self):
        from src.download.frameworks import framework_catalog

        tool = next(tool for tool in framework_catalog.TOOLS if tool.name == "lemonade_server")
        self.assertEqual(tool.repo, "lemonade-sdk/lemonade")
        self.assertEqual(tool.release_type, cfg.ReleaseType.RELEASE)
        self.assertTrue(cfg.tool_in_use(tool, "windows"))
        self.assertIn("llm-chat", framework_catalog.tool_groups(tool.name))
