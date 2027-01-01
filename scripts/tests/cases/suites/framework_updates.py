import contextlib
import io
import tarfile
import unittest
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.shared import framework_taxonomy as taxonomy
from scripts.download.frameworks import framework_catalog as cfg
from scripts.download.frameworks import update_frameworks as entry
from scripts.download.frameworks import update_shared as updater
from scripts.download.frameworks import update_types
from scripts.download.frameworks.llamacpp import updates as llamacpp_updates
from scripts.download.frameworks.shared import other_updates
from scripts.download.frameworks.speech.asr import whispercpp
from scripts.shared.timing import timed
from scripts.tests.shared.framework_update_fixtures import FakeJson, FakeResult, FakeRun
from scripts.tests.shared.paths import CasePaths


class FakeHttpResponse:
    def __init__(self, content: bytes):
        self.content = content
        self.chunks = [content]

    def raise_for_status(self) -> None:
        return None

    def iter_content(self, chunk_size: int = 0):
        return iter(self.chunks)


class MirrorRun(FakeRun):
    """FakeRun that materializes the cooldown mirror clone the pip-constraints step reads."""

    def __call__(self, command, **kwargs):
        result = super().__call__(command, **kwargs)
        if "clone" in command and "cooldown_mirror" in str(command[-1]):
            mirror = Path(command[-1])
            mirror.mkdir(parents=True, exist_ok=True)
            (mirror / "requirements.txt").write_text("requests\ntorch\n", encoding="utf-8")
        if "compile" in command and "-o" in command and not result.returncode:
            Path(command[command.index("-o") + 1]).write_text("requests==2.0\n", encoding="utf-8")
        return result


class FrameworkUpdates(unittest.TestCase):
    pi_tool = next(tool for tool in cfg.TOOLS if tool.package == "@earendil-works/pi-coding-agent")

    def test_category_selects_only_one_purpose_and_preserves_check_only(self):
        tools = [
            cfg.ToolSpec("coding_agent/demo", "tool.exe", cfg.ReleaseType.DATE),
            cfg.ToolSpec("speech/asr/demo", "tool.exe", cfg.ReleaseType.DATE),
        ]
        seen: list[tuple[str, bool]] = []

        def check(tool: cfg.ToolSpec, _folder: Path, check_only: bool, summary: updater.UpdateSummary | None = None):
            seen.append((tool.name, check_only))
            assert summary is not None
            summary.record(tool, "current")
            return True

        with CasePaths(__file__).temporary_directory() as folder:
            runtime = entry.UpdateRuntime(
                tools=tools, process_tool=check, cache_dir=Path(folder), logs_dir=Path(folder)
            )
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(entry.main(["--category", "asr", "--check-only"], runtime=runtime), 0)
        self.assertEqual(seen, [("speech/asr/demo", True)])
        self.assertIn(f"=== {taxonomy.FAMILY_TITLES['speech'].upper()} ===", output.getvalue())
        self.assertIn("ASR:", output.getvalue())
        self.assertNotIn("=== HARNESSES ===", output.getvalue())

    def test_tar_release_keeps_sibling_native_libraries(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            scratch = root / "scratch"
            scratch.mkdir()
            archive = io.BytesIO()
            with tarfile.open(fileobj=archive, mode="w:bz2") as output:
                for name in ("bin/tts.exe", "lib/onnxruntime.dll", "share/espeak/data"):
                    data = b"required runtime asset"
                    member = tarfile.TarInfo("vendor/" + name)
                    member.size = len(data)
                    output.addfile(member, io.BytesIO(data))
            destination = root / "frameworks/sherpa"
            hooks = updater.UpdateHooks(http_get=lambda _url, **_kwargs: FakeHttpResponse(archive.getvalue()))
            updater.update_tool(
                {"name": "sherpa.tar.bz2", "browser_download_url": "https://example.test/archive"},
                destination,
                scratch,
                "bin/tts.exe",
                hooks=hooks,
                frameworks_dir=root / "frameworks",
                base_dir=root,
            )
            self.assertTrue((destination / "bin/tts.exe").is_file())
            self.assertTrue((destination / "lib/onnxruntime.dll").is_file())
            self.assertTrue((destination / "share/espeak/data").is_file())

    def test_official_audiocpp_rocm_asset_selection(self):
        """the release zip is the ROCm arm this host updates. The self-built HIP package is the parked one."""
        tool = next(tool for tool in cfg.TOOLS if tool.name == "speech/both/audiocpp/rocm")
        self.assertTrue(tool.in_use)
        self.assertEqual(tool.release_type, cfg.ReleaseType.DATE)
        from scripts.shared.platform import api as platform_api

        windows_plain = {
            "name": "audio-v0.9.7-bin-windows-x64-rocm10.0.0-test.zip",
            "browser_download_url": "https://example.test/windows-plain.zip",
        }
        windows_rocblas = {
            "name": "audio-v0.9.7-bin-windows-x64-rocm10.0.0-rocblas-test.zip",
            "browser_download_url": "https://example.test/windows-rocblas.zip",
        }
        ubuntu_plain = {
            "name": "audio-v0.9.7-bin-ubuntu-x64-rocm10.0.0-test.tar.gz",
            "browser_download_url": "https://example.test/ubuntu-plain.tar.gz",
        }
        ubuntu_rocblas = {
            "name": "audio-v0.9.7-bin-ubuntu-x64-rocm10.0.0-rocblas-test.tar.gz",
            "browser_download_url": "https://example.test/ubuntu-rocblas.tar.gz",
        }
        payload = {
            "tag_name": "v0.9.7",
            "published_at": "2026-12-01T00:00:00Z",
            "prerelease": False,
            "assets": [ubuntu_plain, windows_plain, ubuntu_rocblas, windows_rocblas],
        }
        expected = windows_rocblas if platform_api.TARGET == "windows" else ubuntu_rocblas
        _, selected = updater.get_release(tool, hooks=updater.UpdateHooks(get_json=FakeJson(payload)))
        self.assertEqual(selected, expected)

    def test_whisper_stable_release_resolves_its_linked_binary_release(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "speech/asr/whispercpp/vulkan-build")
        payload = {
            "tag_name": "v1.9.5",
            "assets": [],
            "body": "Nightly build: [b5454](https://github.com/ggml-org/whisper.cpp/releases/tag/b5454)",
        }
        self.assertEqual(whispercpp._latest_source_tag(tool, get_json=FakeJson(payload)), "b5454")

    def test_stable_llamacpp_fallback_resolves_the_linked_nightly_asset(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "llamacpp/vulkan-stable")
        stable: dict[str, object] = {
            "tag_name": "v1.2.0",
            "published_at": "2026-12-16T10:53:23Z",
            "prerelease": False,
            "body": "## Assets\n\n**Nightly build:** [b13368](https://github.com/ggml-org/llama.cpp/releases/tag/b13368)",
            "assets": [{"name": "nightly-tag.txt", "browser_download_url": "https://example.test/nightly-tag.txt"}],
        }
        nightly: dict[str, object] = {
            "tag_name": "b13368",
            "published_at": "2026-12-16T10:53:23Z",
            "prerelease": True,
            "assets": [
                {
                    "name": "llama-b13368-bin-ubuntu-vulkan-x64.tar.gz",
                    "browser_download_url": "https://example.test/linux.tar.gz",
                },
                {
                    "name": "llama-b13368-bin-win-vulkan-x64.zip",
                    "browser_download_url": "https://example.test/windows.zip",
                },
            ],
        }
        calls: list[str] = []

        def get_json(url: str, *_args: object, **_kwargs: object) -> dict[str, object]:
            calls.append(url)
            if url.endswith("/releases/latest"):
                return stable
            if url.endswith("/releases/tags/b13368"):
                return nightly
            raise AssertionError(url)

        from scripts.shared.platform import api as platform_api

        release, asset = llamacpp_updates.stable_release(tool, updater.UpdateHooks(get_json=get_json))
        self.assertEqual(release["tag_name"], "v1.2.0")
        expected = (
            "llama-b13368-bin-win-vulkan-x64.zip"
            if platform_api.TARGET == "windows"
            else "llama-b13368-bin-ubuntu-vulkan-x64.tar.gz"
        )
        self.assertEqual(asset["name"], expected)
        self.assertEqual(len(calls), 2)
        self.assertIsNotNone(tool.version_regex)
        self.assertRegex("version: 1.2.0-dev (build 13368, commit 7b923e6)", tool.version_regex or "")
        self.assertIs(updater.RELEASE_RESOLVERS.get(tool.name), llamacpp_updates.stable_release)

    def test_the_native_whisper_build_is_the_only_whisper_entry(self):
        tools = [tool for tool in cfg.TOOLS if tool.name.startswith("speech/asr/whispercpp/")]
        self.assertEqual({tool.name for tool in tools}, {"speech/asr/whispercpp/vulkan-build"})
        built = tools[0]
        self.assertTrue(built.in_use)
        self.assertEqual(built.release_type, cfg.ReleaseType.NATIVE_BUILD)

    def test_final_status_groups_appear_once_in_order_and_unused_tools_are_not_processed(self):
        """Inactive entries are ignored outright: not checked, not listed."""
        tools = [
            cfg.ToolSpec("benchmarks/patched-source", "", cfg.ReleaseType.SOURCE),
            cfg.ToolSpec("benchmarks/unused-a", "", cfg.ReleaseType.BAT, in_use=False),
            cfg.ToolSpec("benchmarks/unused-b", "", cfg.ReleaseType.BAT, in_use=False),
        ]

        def process(tool: cfg.ToolSpec, _folder: Path, _check: bool, summary: updater.UpdateSummary | None = None):
            updater.report_rebuild(tool, summary)
            return True

        with CasePaths(__file__).temporary_directory() as folder:
            runtime = entry.UpdateRuntime(
                tools=tools,
                process_tool=process,
                toolchain_check=lambda: [],
                cache_dir=Path(folder),
                logs_dir=Path(folder),
            )
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(entry.main(["--check-only"], runtime=runtime), 0)
        text = output.getvalue()
        self.assertEqual(text.count("| manual merge/rebuild |"), 1)
        self.assertNotIn("NOT CURRENTLY IN USE", text)
        self.assertNotIn("benchmarks/unused-a", text)
        self.assertNotIn("benchmarks/unused-b", text)
        self.assertNotIn("=== benchmarks/unused-a ===", text)

    def test_strata_is_never_checked_here(self):
        """Strata updates only inside its own app, so this updater has no entry and no handler."""
        self.assertFalse([tool for tool in cfg.TOOLS if tool.name == "strata"])
        self.assertNotIn("strata", {release.value for release in cfg.ReleaseType})

    def test_polystrata_tracks_its_source_checkout(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "polystrata")
        self.assertEqual(
            (tool.repo, tool.branch, tool.release_type, tool.rebuild_required, tool.in_use),
            ("simplexai-labs/PolyStrata", "main", cfg.ReleaseType.SOURCE, False, True),
        )
        self.assertEqual(project_cfg.framework_install_dir("polystrata").parts[-2:], ("llm", "polystrata"))

    def test_a_deferred_entry_says_why_instead_of_reading_as_unused(self):
        deferred = cfg.ToolSpec("benchmarks/demo", "", cfg.ReleaseType.SOURCE, in_use=False, deferred_reason="parked")
        unused = cfg.ToolSpec("benchmarks/other", "", cfg.ReleaseType.SOURCE, in_use=False)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertTrue(updater.process_tool(deferred, Path("unused"), True))
            self.assertTrue(updater.process_tool(unused, Path("unused"), True))
        text = output.getvalue()
        self.assertIn("Status: DEFERRED (skipped): parked", text)
        self.assertIn("Status: NOT CURRENTLY IN USE (skipped)", text)

    def _comfyui_tool(self):
        return next(tool for tool in cfg.TOOLS if tool.name == "comfyui/rocm")

    updater_bat = (
        '@echo off\nset "REPO_URL=https://github.com/patientx-cfz/comfyui-rocm"\n'
        'call :UpdateCustomNode "ComfyUI-Manager" "https://github.com/Comfy-Org/ComfyUI-Manager"\n'
        "call :UpdateSageAttention\n"
    )

    def _bat_run(self, tool, payload, results):
        run = MirrorRun(results)
        hooks = updater.UpdateHooks(run=run, get_json=FakeJson(payload))
        with CasePaths(__file__).temporary_directory() as folder:
            summary = updater.UpdateSummary()
            updater_exe = Path(folder) / tool.exe
            updater_exe.write_text(self.updater_bat, encoding="utf-8")
            venv = Path(folder) / "python_env"
            venv.mkdir(parents=True, exist_ok=True)
            (venv / "pyvenv.cfg").write_text("version = 3.12.0\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as output:
                other_updates.process_bat(tool, Path(folder), updater_exe, False, summary, hooks=hooks)
        return run, summary, output.getvalue()

    def _run_comfyui_update(self, results, sha: str = "remote"):
        tool = self._comfyui_tool()
        run, summary, _text = self._bat_run(tool, {"sha": sha}, results)
        return tool, run, summary

    def test_comfyui_mirror_replaces_a_read_only_git_object(self):
        tool = self._comfyui_tool()
        run = FakeRun([FakeResult(), FakeResult(), FakeResult()])
        with CasePaths(__file__).temporary_directory() as folder:
            dest = Path(folder)
            mirror = dest / other_updates.MIRROR_NAME
            readonly = mirror / ".git" / "objects" / "00" / "readonly-object"
            readonly.parent.mkdir(parents=True)
            readonly.write_bytes(b"x")
            readonly.chmod(0o444)
            with contextlib.redirect_stdout(io.StringIO()):
                other_updates._prepare_mirror(tool, dest, "aged-head", "head", hooks=updater.UpdateHooks(run=run))
            self.assertFalse(mirror.exists())

    def test_comfyui_commit_match_skips_the_external_updater(self):
        """one call: the commit comparison. The updater never runs when the commits match."""
        tool = self._comfyui_tool()
        run = FakeRun([FakeResult(stdout="abc\n")])
        hooks = updater.UpdateHooks(run=run, get_json=FakeJson({"sha": "abc"}))
        with CasePaths(__file__).temporary_directory() as folder, contextlib.redirect_stdout(io.StringIO()) as output:
            summary = updater.UpdateSummary()
            other_updates.process_bat(tool, Path(folder), Path(folder) / tool.exe, False, summary, hooks=hooks)
        self.assertIn("UP TO DATE", output.getvalue())
        self.assertEqual(summary.current, [tool.name])
        self.assertEqual(len(run.calls), 1)

    def test_comfyui_newer_commit_runs_the_external_updater_and_records_success(self):
        """rev-parse, merge-base, mirror clone, uv compile, vendor run, vendor-node clone and its checkout."""
        tool, run, summary = self._run_comfyui_update(
            [
                FakeResult(stdout="local\n"),
                FakeResult(returncode=1),
                FakeResult(returncode=0),
                FakeResult(returncode=0),
                FakeResult(returncode=0),
                FakeResult(returncode=0),
                FakeResult(returncode=0),
            ]
        )
        self.assertEqual(len(run.calls), 7)
        self.assertIn("PIP_CONSTRAINT", run.calls[4][1].get("env") or {})
        self.assertTrue(summary.current[0].startswith(tool.name))
        self.assertEqual(summary.failures, [])

    def test_a_failed_external_updater_is_a_failure_not_an_available_update(self):
        """a fetch that dies mid-transfer must not read as a finished update."""
        tool, _run, summary = self._run_comfyui_update(
            [
                FakeResult(stdout="local\n"),
                FakeResult(returncode=1),
                FakeResult(returncode=0),
                FakeResult(returncode=0),
                FakeResult(returncode=1),
            ]
        )
        self.assertTrue(summary.failures[0].startswith(tool.name))
        self.assertIn("exit", summary.failures[0])
        self.assertEqual(summary.available, [])

    def test_comfyui_updater_self_delete_after_completion_counts_as_success(self):
        tool, _run, summary = self._run_comfyui_update(
            [
                FakeResult(stdout="local\n"),
                FakeResult(returncode=1),
                FakeResult(returncode=0),
                FakeResult(returncode=0),
                FakeResult(returncode=1, stdout="Update complete!\nThe batch file cannot be found.\n"),
                FakeResult(returncode=0),
                FakeResult(returncode=0),
            ]
        )
        self.assertTrue(summary.current[0].startswith(tool.name))
        self.assertEqual(summary.failures, [])

    def test_the_vendor_copy_is_retargeted_at_the_mirror_with_its_steps_muted(self):
        patched = other_updates._patch_updater(self.updater_bat, "C:/mirror")
        self.assertIn('set "REPO_URL=C:/mirror"', patched)
        self.assertIn('rem call :UpdateCustomNode "ComfyUI-Manager"', patched)
        self.assertIn("rem call :UpdateSageAttention", patched)
        with self.assertRaises(updater.UpdateError):
            other_updates._patch_updater("@echo off\nrem nothing to patch\n", "C:/mirror")

    def test_a_batch_update_mirrors_the_aged_commit_and_defers_when_none_is_old_enough(self):
        from datetime import UTC, datetime, timedelta

        tool = self._comfyui_tool()
        now = datetime.now(UTC)
        entries = [
            {"sha": "fresh-head", "commit": {"committer": {"date": (now - timedelta(days=1)).isoformat()}}},
            {"sha": "aged-head", "commit": {"committer": {"date": (now - timedelta(days=30)).isoformat()}}},
        ]
        run, summary, text = self._bat_run(
            tool,
            entries,
            [
                FakeResult(stdout="old\n"),
                FakeResult(returncode=1),
                FakeResult(returncode=0),
                FakeResult(returncode=0),
                FakeResult(returncode=0),
                FakeResult(returncode=0),
                FakeResult(returncode=0),
                FakeResult(returncode=0),
                FakeResult(returncode=0),
            ],
        )
        self.assertIn("Cooldown target", text)
        self.assertIn("aged-head", text)
        fetches = [call[0] for call in run.calls if "fetch" in call[0]]
        self.assertEqual(len(fetches), 1)
        self.assertIn("aged-head", fetches[0])
        self.assertTrue(summary.current[0].startswith(tool.name))

        fresh_only = [
            {"sha": "fresh-1", "commit": {"committer": {"date": (now - timedelta(days=1)).isoformat()}}},
            {"sha": "fresh-2", "commit": {"committer": {"date": (now - timedelta(days=2)).isoformat()}}},
        ]
        run, summary, text = self._bat_run(tool, fresh_only, [FakeResult(stdout="old\n")])
        self.assertIn("deferred", text)
        self.assertEqual(len(run.calls), 1)
        self.assertEqual(summary.current, [tool.name])

    def test_a_failed_aged_pip_resolution_defers_the_whole_batch_update(self):
        """no aged resolution, no vendor run: nothing installs at all."""
        tool = self._comfyui_tool()
        run, summary, text = self._bat_run(
            tool,
            {"sha": "remote"},
            [
                FakeResult(stdout="local\n"),
                FakeResult(returncode=1),
                FakeResult(returncode=0),
                FakeResult(returncode=1, stderr="no version satisfies requests\n"),
            ],
        )
        self.assertIn("pip aged resolution unavailable", text)
        self.assertFalse(any(other_updates.RELAUNCH_NAME in str(call[0][-1]) for call in run.calls))
        self.assertTrue(summary.current[0].startswith(tool.name))
        self.assertEqual(summary.available, [])
        self.assertEqual(summary.failures, [])

    def test_a_fresh_sageattention_release_is_skipped(self):
        from datetime import UTC, datetime, timedelta

        fresh = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        releases = [
            {
                "published_at": fresh,
                "assets": [
                    {
                        "name": "sageattention-2.2.0-py3-none-any.whl",
                        "browser_download_url": "https://example.test/wheel.whl",
                    }
                ],
            }
        ]
        run = FakeRun([])
        hooks = updater.UpdateHooks(run=run, get_json=FakeJson(releases))
        with CasePaths(__file__).temporary_directory() as folder:
            dest = Path(folder)
            python = dest / "python_env" / "python.exe"
            python.parent.mkdir(parents=True)
            python.write_bytes(b"exe")
            with contextlib.redirect_stdout(io.StringIO()) as output:
                other_updates._update_sageattention(dest, hooks=hooks)
        self.assertIn("sageattention skipped", output.getvalue())
        self.assertEqual(run.calls, [])

    def test_the_updater_runs_under_the_relaunch_name_and_removes_its_copy(self):
        """that name disables the vendor's self-relaunch, whose second window would outlive this run."""
        run = FakeRun([FakeResult(returncode=0)])
        with CasePaths(__file__).temporary_directory() as folder:
            dest = Path(folder)
            exe = dest / "comfyui-rocm-updater.bat"
            exe.write_text("@echo off\n", encoding="utf-8")
            code = other_updates._run_updater(exe, dest, hooks=updater.UpdateHooks(run=run))
            self.assertEqual(code, 0)
            command = run.calls[0][0]
            self.assertEqual(Path(command[-1]).name, other_updates.RELAUNCH_NAME)
            self.assertFalse((dest / other_updates.RELAUNCH_NAME).exists())
            self.assertTrue(exe.is_file(), "the installed script is read, never rewritten")

    def test_a_run_prints_where_its_minutes_went(self):
        summary = updater.UpdateSummary()
        summary.timings["benchmarks/demo"] = {"check": 1.5, "update": 2.0}
        summary.timings["coding_agent/demo"] = {"check": 0.5}
        with contextlib.redirect_stdout(io.StringIO()) as output:
            summary.print_timings()
        text = output.getvalue()
        self.assertIn("| tool", text)
        self.assertIn("2.0 s", text)
        self.assertIn("| total", text)

    def test_a_single_tool_timing_does_not_add_a_duplicate_total(self):
        summary = updater.UpdateSummary()
        summary.timings["benchmarks/demo"] = {"check": 1.5}
        with contextlib.redirect_stdout(io.StringIO()) as output:
            summary.print_timings()
        self.assertNotIn("| total", output.getvalue())

    def test_a_current_only_table_drops_the_detail_column(self):
        summary = updater.UpdateSummary()
        tool = cfg.ToolSpec("benchmarks/demo", "", cfg.ReleaseType.SOURCE)
        summary.record(tool, "current")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            summary.print()
        text = output.getvalue()
        self.assertNotIn("| detail", text)
        self.assertRegex(text, r"\| benchmarks/demo\s+\| git fast-forward\s+\| -\s+\|")

    def test_summary_collapses_a_component_onto_one_line(self):
        summary = updater.UpdateSummary()
        app = cfg.ToolSpec("coding_agent/demo-app", "", cfg.ReleaseType.DESKTOP)
        summary.record(app, "current", "engine: 0.1.57")
        summary.record(app, "current", "app: 0.2.11")
        pi = next(tool for tool in cfg.TOOLS if tool.name == "coding_agent/pi")
        summary.record(pi, "current")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            summary.print()
        text = output.getvalue()
        self.assertIn("| coding_agent/demo-app ", text)
        self.assertIn("engine: 0.1.57; app: 0.2.11", text)
        self.assertIn("| coding_agent/pi ", text)
        self.assertNotIn("(current)", text)

    def test_every_release_type_maps_to_one_reported_update_kind(self):
        self.assertEqual(set(update_types.KIND_OF_RELEASE), set(cfg.ReleaseType))
        self.assertLessEqual(set(update_types.KIND_OF_RELEASE.values()), set(update_types.UPDATE_KINDS))
        self.assertIn("git fast-forward + build", update_types.UPDATE_KINDS)
        self.assertIn("git snapshot + build", update_types.UPDATE_KINDS)
        self.assertEqual(len(update_types.UPDATE_KINDS), len(set(update_types.UPDATE_KINDS)))

    def test_summary_nests_status_under_update_kind_inside_its_category(self):
        """the actionable row sorts above the current one, and a current row shows a dash."""
        summary = updater.UpdateSummary()
        git = cfg.ToolSpec("benchmarks/git-demo", "", cfg.ReleaseType.SOURCE)
        npm = cfg.ToolSpec("benchmarks/npm-demo", "", cfg.ReleaseType.NPM)
        release = cfg.ToolSpec("speech/asr/demo", "", cfg.ReleaseType.DATE)
        summary.record(git, "current")
        summary.record(npm, "available")
        summary.record(release, "available")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            summary.print()
        text = output.getvalue()
        speech_heading = f"=== {taxonomy.FAMILY_TITLES['speech'].upper()} ==="
        asr = text.split(speech_heading, 1)[1].split("=== BENCHMARKS ===", 1)[0]
        benchmarks = text.split("=== BENCHMARKS ===", 1)[1]
        self.assertIn("ASR:", asr)
        self.assertLess(benchmarks.index("benchmarks/npm-demo"), benchmarks.index("benchmarks/git-demo"))
        self.assertIn("| benchmarks/git-demo", benchmarks)
        self.assertRegex(benchmarks, r"\| benchmarks/git-demo\s+\| git fast-forward\s+\| - ")
        self.assertIn("| benchmarks/npm-demo", benchmarks)
        self.assertIn("git fast-forward", benchmarks)
        self.assertIn("npm package", benchmarks)
        self.assertNotIn("npm package", asr)
        self.assertIn("github release", asr)
        self.assertIn("| speech/asr/demo", asr)

    def test_a_component_split_across_update_kinds_is_expanded_not_repeated(self):
        summary = updater.UpdateSummary()
        cli = cfg.ToolSpec("coding_agent/demo", "", cfg.ReleaseType.NPM)
        app = cfg.ToolSpec("coding_agent/demo-desktop", "", cfg.ReleaseType.DESKTOP, group="coding_agent/demo")
        summary.record(cli, "current")
        summary.record(app, "current")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            summary.print()
        text = output.getvalue()
        self.assertIn("| coding_agent/demo ", text)
        self.assertIn("| coding_agent/demo-desktop", text)

    def test_a_failure_names_its_own_entry_instead_of_the_collapsed_group(self):
        summary = updater.UpdateSummary()
        speed = next(tool for tool in cfg.TOOLS if tool.name == "benchmarks/speed-bench")
        club = next(tool for tool in cfg.TOOLS if tool.name == "benchmarks/club-rdna16")
        summary.record(club, "current")
        summary.record(speed, "failures")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            summary.print()
        text = output.getvalue()
        self.assertIn("| benchmarks/club-rdna16", text)
        self.assertIn("| benchmarks/speed-bench", text)
        self.assertIn("check failed", text)

    def test_broken_but_updating_tools_get_their_own_category(self):
        from scripts.download.frameworks import update_frameworks

        hrx = next(tool for tool in cfg.TOOLS if tool.name == "hrx/hrx-system")
        summary = updater.UpdateSummary()
        summary.record(hrx, "current")
        for label in update_frameworks._broken_tools([hrx]):
            summary.overrides[label] = "broken"
        with contextlib.redirect_stdout(io.StringIO()) as output:
            summary.print()
        text = output.getvalue()
        broken = text.split("=== BROKEN BUT UPDATING ===", 1)[1]
        self.assertIn("hrx/hrx-system", broken)

    def test_custom_node_behind_its_origin_is_detected(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            config = root / "custom_nodes" / "Node-A" / ".git"
            config.mkdir(parents=True)
            (config / "config").write_text(
                '[remote "origin"]\n\turl = https://github.com/owner/node-a.git\n', encoding="utf-8"
            )
            run = FakeRun([FakeResult(stdout="main\n"), FakeResult(stdout="abc1234\n")])
            hooks = updater.UpdateHooks(run=run, get_json=FakeJson({"sha": "def5678"}))
            drift = other_updates.checkout_drift(root / "custom_nodes", {"ComfyUI-Manager"}, hooks=hooks)
        self.assertEqual(drift, [("Node-A", "abc1234", "def5678", False)])

    def test_managed_nodes_are_read_from_the_vendor_updater(self):
        with CasePaths(__file__).temporary_directory() as folder:
            script = Path(folder) / "updater.bat"
            script.write_text(
                'call :UpdateCustomNode "ComfyUI-Manager" "https://github.com/Comfy-Org/ComfyUI-Manager"\n'
                'call :UpdateCustomNode "ComfyUI-INT8-Fast-ROCM" "https://github.com/patientx/ComfyUI-INT8-Fast-ROCM"\n',
                encoding="utf-8",
            )
            self.assertEqual(
                other_updates.managed_nodes(script),
                [
                    ("ComfyUI-Manager", "https://github.com/Comfy-Org/ComfyUI-Manager"),
                    ("ComfyUI-INT8-Fast-ROCM", "https://github.com/patientx/ComfyUI-INT8-Fast-ROCM"),
                ],
            )

    def test_matching_core_commit_with_a_behind_node_still_queues_the_updater(self):
        tool = self._comfyui_tool()
        run = FakeRun([FakeResult(stdout="core\n")])
        hooks = updater.UpdateHooks(
            run=run,
            get_json=FakeJson({"sha": "core"}),
            checkout_drift=lambda _folder, _managed, **_kwargs: [("Node-A", "node1", "node2", False)],
        )
        with CasePaths(__file__).temporary_directory() as folder, contextlib.redirect_stdout(io.StringIO()) as output:
            summary = updater.UpdateSummary()
            other_updates.process_bat(tool, Path(folder), Path(folder) / tool.exe, True, summary, hooks=hooks)
        self.assertIn("Node-A", output.getvalue())
        self.assertIn("updater pull", output.getvalue())
        self.assertEqual(summary.available[0].split(" :: ")[0], tool.name)
        self.assertIn("custom node(s) behind", summary.available[0])

    def test_all_checks_and_grouped_plan_precede_updates_and_failed_checks_are_not_applied(self):
        tools = [
            cfg.ToolSpec(name, "", cfg.ReleaseType.SOURCE)
            for name in ("benchmarks/new", "benchmarks/current", "benchmarks/patched", "benchmarks/broken")
        ]
        tools.append(cfg.ToolSpec("benchmarks/unused", "", cfg.ReleaseType.BAT, in_use=False))
        events = []

        def process(tool: cfg.ToolSpec, _folder: Path, check_only: bool, summary: updater.UpdateSummary | None = None):
            events.append((tool.name, check_only))
            if check_only:
                print("[INFO] Status: SOURCE UP TO DATE")
                assert summary is not None
                summary.record(
                    tool,
                    {
                        "benchmarks/new": "available",
                        "benchmarks/current": "current",
                        "benchmarks/patched": "manual_rebuild",
                        "benchmarks/broken": "available",
                    }[tool.name],
                )
                return tool.name != "benchmarks/broken"
            self.assertEqual(events[:4], [(tool.name, True) for tool in tools[:4]])
            self.assertEqual(tool.name, "benchmarks/new")
            return True

        with CasePaths(__file__).temporary_directory() as folder:
            runtime = entry.UpdateRuntime(
                tools=tools,
                process_tool=process,
                toolchain_check=lambda: [],
                toolchain_apply=lambda _rows: False,
                cache_dir=Path(folder),
                logs_dir=Path(folder),
            )
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(entry.main(["--yes"], runtime=runtime), 1)
            text = output.getvalue()
            self.assertNotIn("Status: SOURCE UP TO DATE", text)
            self.assertIn("1 up to date", text)
            self.assertIn("1 update available", text)
            self.assertLess(text.index("check failed"), text.index("=== APPLYING UPDATES ==="))
            self.assertNotIn("NOT CURRENTLY IN USE", text)
            self.assertNotIn(("benchmarks/unused", True), events)
            self.assertEqual(events[-1], ("benchmarks/new", False))
            log = next(Path(folder).rglob("*.log")).read_text()
            self.assertIn("Status: SOURCE UP TO DATE", log)

    def test_pi_package_installation_is_deferred_until_after_all_checks(self):
        events = []

        def process(tool: cfg.ToolSpec, _folder: Path, check_only: bool, summary: updater.UpdateSummary | None = None):
            events.append("check")
            self.assertTrue(check_only)
            assert summary is not None
            summary.record(tool, "current")
            return True

        with CasePaths(__file__).temporary_directory() as folder:
            runtime = entry.UpdateRuntime(
                tools=[self.pi_tool],
                process_tool=process,
                toolchain_check=lambda: [],
                toolchain_apply=lambda _rows: False,
                pi_sync_plan=lambda: (["new-extension"], []),
                pi_sync=lambda **_kwargs: events.append("sync"),
                cache_dir=Path(folder),
                logs_dir=Path(folder),
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(entry.main(["--yes"], runtime=runtime), 0)
        self.assertEqual(events, ["check", "sync"])

    def test_pending_patch_backups_use_fresh_local_state_without_merging(self):
        tool = cfg.hrx_tools()[0]
        summary = updater.UpdateSummary(patch_sources=[(tool, Path("source"), "upstream")])
        run = FakeRun([FakeResult(stdout="fresh-head\n"), FakeResult(stdout=" M local.cpp\n")])
        snapshots: list[tuple[object, ...]] = []

        def snapshot(*args):
            snapshots.append(args)
            return Path("backup")

        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(
                updater.save_pending_patches(
                    summary, io.StringIO(), hooks=updater.UpdateHooks(run=run, snapshot=snapshot)
                )
            )
        self.assertEqual(snapshots, [(tool, Path("source"), "fresh-head", "upstream", " M local.cpp\n")])
        self.assertEqual(len(run.calls), 2)
        self.assertFalse(any("pull" in call[0] for call in run.calls))

    def test_asset_checksum_mismatch_prevents_replacement(self):
        asset: updater.Asset = {
            "name": "tool.zip",
            "browser_download_url": "https://example.test/tool.zip",
            "digest": "sha256:" + "0" * 64,
        }
        replaced: list[object] = []
        hooks = updater.UpdateHooks(
            http_get=lambda _url, **_kwargs: FakeHttpResponse(b"wrong content"),
            replace=lambda staged, dest: replaced.append((staged, dest)),
        )
        with CasePaths(__file__).temporary_directory() as folder:
            with self.assertRaisesRegex(updater.UpdateError, "checksum mismatch"):
                updater.update_tool(
                    asset, Path(folder) / "tool", Path(folder), "tool.exe", hooks=hooks, frameworks_dir=Path(folder)
                )
            self.assertEqual(replaced, [])

    def test_clean_build_only_source_reports_a_build_and_pulls_only_when_applying(self):
        tool = cfg.ToolSpec("avalon", "", cfg.ReleaseType.SOURCE, repo="example/avalon", rebuild_required=True)
        response = FakeJson({"sha": "upstream"})
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            self.assertFalse(root.exists() and any(root.iterdir()))
            run = FakeRun(
                [FakeResult(stdout="base\n"), FakeResult(returncode=1), FakeResult(stdout="0\n"), FakeResult(stdout="")]
            )
            hooks = updater.UpdateHooks(get_json=response, run=run, check_output=lambda *_args, **_kwargs: "base\n")
            summary = updater.UpdateSummary()
            self.assertEqual(updater.process_source(tool, root, True, summary=summary, hooks=hooks), "base")
            self.assertEqual(summary.source_build, ["avalon"])
            self.assertIn("avalon", summary.apply_keys)
            self.assertFalse(any("pull" in call[0] for call in run.calls))

            run = FakeRun(
                [
                    FakeResult(stdout="base\n"),
                    FakeResult(returncode=1),
                    FakeResult(stdout="0\n"),
                    FakeResult(stdout=""),
                    FakeResult(),
                ]
            )
            hooks = updater.UpdateHooks(get_json=response, run=run, check_output=lambda *_args, **_kwargs: "base\n")
            summary = updater.UpdateSummary()
            updater.process_source(tool, root, False, summary=summary, hooks=hooks)
            self.assertTrue(any("pull" in call[0] for call in run.calls))
            self.assertEqual(summary.manual_rebuild, [])
            self.assertEqual(summary.source_build, ["avalon"])

    def test_source_with_local_edits_reports_a_merge_instead_of_failing_the_pull(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "avalon")
        response = FakeJson({"sha": "upstream"})
        run = FakeRun(
            [
                FakeResult(stdout="base\n"),
                FakeResult(returncode=1),
                FakeResult(stdout="0\n"),
                FakeResult(stdout=" M ggml/src/ggml-cuda/moe-cache.cu\n"),
            ]
        )
        hooks = updater.UpdateHooks(get_json=response, run=run, check_output=lambda *_args, **_kwargs: "base\n")
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            summary = updater.UpdateSummary()
            self.assertEqual(updater.process_source(tool, root, False, summary=summary, hooks=hooks), "base")
            self.assertFalse(any("pull" in call[0] for call in run.calls))
            self.assertEqual(summary.manual_rebuild, ["avalon"])
            self.assertEqual(summary.source_build, [])

    def test_local_commit_ahead_of_upstream_blocks_the_pull(self):
        tool = next(tool for tool in cfg.TOOLS if tool.name == "avalon")
        response = FakeJson({"sha": "upstream"})
        run = FakeRun([FakeResult(stdout="base\n"), FakeResult(returncode=1), FakeResult(stdout="1\n", returncode=0)])
        hooks = updater.UpdateHooks(get_json=response, run=run, check_output=lambda *_args, **_kwargs: "base\n")
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            summary = updater.UpdateSummary()
            updater.process_source(tool, root, False, summary=summary, hooks=hooks)
            self.assertFalse(any("pull" in call[0] for call in run.calls))
            self.assertFalse(any("rebase" in call[0] for call in run.calls))
            self.assertEqual(summary.manual_rebuild, ["avalon"])
            self.assertEqual(summary.source_build, [])

    def test_reinstall_includes_an_inactive_row(self):
        from scripts.download.frameworks import framework_catalog as cfg

        inactive = cfg.ToolSpec(
            "benchmarks/parked",
            "Parked",
            "frameworks",
            cfg.ReleaseType.BAT,
            "llm/parked",
            in_use=False,
            deferred_reason="parked",
        )
        seen = []

        def process(tool, _folder, check_only, summary=None):
            seen.append((tool.name, tool.in_use, check_only))
            return True

        with CasePaths(__file__).temporary_directory() as folder:
            runtime = entry.UpdateRuntime(
                tools=[inactive],
                process_tool=process,
                toolchain_check=lambda: [],
                cache_dir=Path(folder) / "cache",
                logs_dir=Path(folder) / "logs",
            )
            self.assertEqual(
                entry.main(["--only", "benchmarks/parked", "--reinstall", "--check-only"], runtime=runtime), 0
            )
        self.assertEqual(seen, [("benchmarks/parked", True, True)])

    def test_reinstall_requires_only(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            entry.main(["--reinstall", "--check-only"])


if __name__ == "__main__":
    with timed("shared/framework_updates"):
        unittest.main()
