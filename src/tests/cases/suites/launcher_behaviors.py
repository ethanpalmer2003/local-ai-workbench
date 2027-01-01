import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from src.config import project_config as project_cfg
from src.config.shared import contexts
from src.config.trash import archive_path, trash_dir
from src.download.frameworks.llamacpp.windows import rdna_build as llamacpp_rdna_build
from src.launchers import launch_util
from src.launchers.llamacpp.llamacpp import LlamaConfig, LlamaMonitor
from src.launchers.runtime import gpu_memory
from src.shared.timing import timed
from src.tests.shared.model_free import fixture_processes
from src.tests.shared.paths import CasePaths
from src.tests.shared.workbook_fixtures import FakeWorkbook, FakeWorksheet, WorkbookLoader
from src.tools.input import split_from_csv, voice_model, voice_workflow


def fake_options(command, _title, _log_file, **_kwargs):
    return list(command), {}


@contextlib.contextmanager
def environment(overrides):
    original = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)
    try:
        yield
    finally:
        for key, value in original.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class FakeSpawn:
    def __init__(self, process):
        self.process = process
        self.calls: list[tuple[object, dict[str, object]]] = []

    def __call__(self, command, **kwargs) -> Any:
        self.calls.append((command, kwargs))
        return self.process


class LauncherBehaviors(unittest.TestCase):
    def test_a_console_entry_point_launches_in_the_merged_terminal_and_waits(self):
        started = object()
        launches: list[dict[str, Any]] = []
        waits: list[object] = []

        def launch(**kwargs) -> Any:
            launches.append(kwargs)
            return started

        def wait(process) -> None:
            waits.append(process)

        launch_util.run_console_launcher(launch, arguments=["--flag"], waiter=wait)
        self.assertEqual(launches[0]["extra_args"], ["--flag"])
        self.assertEqual(launches[0]["mode"], launch_util.base_cfg.ConsoleTerminalLaunchMode.MERGE)
        self.assertEqual(waits, [started])

    def test_console_launch_values_control_process_ownership(self):
        for value, dependent in (("split-independent", False), ("split-dependent", True), ("merge", True)):
            with self.subTest(mode=value), CasePaths(__file__).temporary_directory() as folder:
                assigned: list[int] = []
                spawn = FakeSpawn(SimpleNamespace(pid=42))

                launch_util.launch_process(
                    ["backend.exe"],
                    title="test",
                    mode=value,
                    hooks=launch_util.LaunchHooks(
                        spawn=spawn,
                        assign_job=assigned.append,
                        launch_options=fake_options,
                        temp_dir=Path(folder),
                        prune_temp=lambda: 0,
                    ),
                )
                self.assertEqual(len(spawn.calls), 1)
                self.assertEqual(bool(assigned), dependent)

    def test_service_shutdown_terminate_reports_killed_and_survived(self):
        from src.launchers import kill_all_services as shutdown

        candidate = {4242: shutdown.Listener("svc", {("TCP", 9931)})}
        for alive, marker in ((False, "[KILLED]"), (True, "[FAIL]")):
            with self.subTest(alive=alive):
                stopped: list[int] = []
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    shutdown._terminate(candidate, kill=stopped.append, alive=lambda _pid, result=alive: result)
                self.assertEqual(stopped, [4242])
                self.assertIn(marker, output.getvalue())

    def test_one_llamacpp_default_serves_every_use_and_an_override_wins(self):
        """an override naming a build the registry does not hold fails here, not as a KeyError later."""
        from src.config import launcher_base as base_cfg

        self.assertIn(base_cfg.LLAMACPP_DEFAULT_BUILD, base_cfg.LLAMACPP_BUILDS)
        self.assertEqual(base_cfg.llamacpp_build("coding"), base_cfg.LLAMACPP_DEFAULT_BUILD)
        self.assertEqual(base_cfg.llamacpp_build("embeddings"), base_cfg.LLAMACPP_DEFAULT_BUILD)
        with patch.dict(base_cfg._BUILD_OVERRIDES, {"embeddings": "rocm-lemonade"}):
            self.assertEqual(base_cfg.llamacpp_build("embeddings"), "rocm-lemonade")
            self.assertEqual(base_cfg.llamacpp_build("coding"), base_cfg.LLAMACPP_DEFAULT_BUILD)
        with self.assertRaises(ValueError):
            base_cfg.llamacpp_build("unknown-use")
        with (
            patch.dict(base_cfg._BUILD_OVERRIDES, {"coding": "not-a-build"}),
            self.assertRaisesRegex(ValueError, "unknown build"),
        ):
            base_cfg.llamacpp_build("coding")

    def test_a_named_build_without_its_directory_is_refused_at_the_cli(self):
        import argparse
        import tempfile
        from pathlib import Path

        from src.config import launcher_base as base_cfg
        from src.launchers.llamacpp import llamacpp

        parser = argparse.ArgumentParser()
        llamacpp.add_config_args(parser)
        absent = Path(tempfile.gettempdir()) / "llamacpp-absent-build"
        with tempfile.TemporaryDirectory() as folder:
            builds = {
                "absent": base_cfg.LlamacppStartupBuild(bin_dir=absent),
                "present": base_cfg.LlamacppStartupBuild(bin_dir=Path(folder)),
            }
            with patch.dict(base_cfg.LLAMACPP_BUILDS, builds):
                with self.assertRaises(SystemExit):
                    llamacpp.config_from_args(parser.parse_args(["--llama-cpp-build", "absent"]))
                llamacpp.config_from_args(parser.parse_args(["--llama-cpp-build", "present"]))

    def test_hrx_selection_uses_the_normal_profile_and_leaves_default_build_unchanged(self):
        from src.config import launcher_base as base_cfg

        hrx = LlamaConfig(build_name="hrx")
        self.assertEqual(hrx.name, "qwen4")
        self.assertEqual(LlamaConfig(build_dir=hrx.build_dir).name, "qwen4")
        self.assertEqual(LlamaConfig().name, base_cfg.LLAMACPP_ACTIVE_CODING_AGENT_PROFILE)
        command = hrx.build_cmd(Path("test.log"))
        self.assertIn("--reasoning-effort", command)
        self.assertIn("--spec-type", command)
        for flag, expected in (("--ctx-size", str(contexts.REPO_WORK)), ("--cache-type-k", "q8_0")):
            index = max(i for i, value in enumerate(command) if value == flag)
            self.assertEqual(command[index + 1], expected)

    def test_ini_set_replaces_a_profile_key_instead_of_repeating_it(self):
        """a profile extra used to append after the override, so the command carried both values."""
        command = LlamaConfig("qwen4", ini_overrides={"n-cpu-moe": "24", "ctx-size": "98304"}).build_cmd(
            Path("test.log")
        )
        for flag, expected in (("--n-cpu-moe", "24"), ("--ctx-size", "98304")):
            self.assertEqual([command[index + 1] for index, value in enumerate(command) if value == flag], [expected])

    def test_stale_pyinstaller_extractions_are_pruned_but_fresh_ones_survive(self):
        import os
        import time

        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            stale = root / "_MEI100"
            fresh = root / "_MEI200"
            for directory in (stale, fresh):
                directory.mkdir()
                (directory / "payload.dll").write_bytes(b"x")
            old = time.time() - 3 * 86400
            os.utime(stale, (old, old))
            self.assertEqual(launch_util._prune_stale_temp(root=root), 1)
            self.assertFalse(stale.exists())
            self.assertTrue(fresh.exists())

    def test_child_environment_removes_arch_override_without_mutating_parent(self):
        calls: list[dict[str, Any]] = []

        def spawn(command, **kwargs) -> Any:
            calls.append(kwargs)
            return SimpleNamespace(pid=42)

        with CasePaths(__file__).temporary_directory() as folder, environment({"HSA_OVERRIDE_GFX_VERSION": "11.5.1"}):
            launch_util.launch_process(
                ["unused"],
                title="test",
                mode=launch_util.base_cfg.ConsoleTerminalLaunchMode.MERGE,
                env={"HSA_OVERRIDE_GFX_VERSION": None, "ROCR_VISIBLE_DEVICES": "1"},
                hooks=launch_util.LaunchHooks(
                    spawn=spawn,
                    assign_job=lambda _pid: None,
                    launch_options=fake_options,
                    temp_dir=Path(folder),
                    prune_temp=lambda: 0,
                ),
            )
            child_env = calls[0]["env"]
            assert isinstance(child_env, dict)
            self.assertNotIn("HSA_OVERRIDE_GFX_VERSION", child_env)
            self.assertEqual(child_env["ROCR_VISIBLE_DEVICES"], "1")
            self.assertEqual(os.environ["HSA_OVERRIDE_GFX_VERSION"], "11.5.1")

    def test_failed_job_assignment_stops_spawned_process(self):
        waits: list[float | None] = []
        stopped: list[int] = []

        class FakeProcess:
            pid = 42

            def wait(self, timeout: float | None = None):
                waits.append(timeout)
                return 0

        def fail_assignment(_pid: int) -> None:
            raise OSError("assignment failed")

        def spawn(_command, **_kwargs) -> Any:
            return FakeProcess()

        with CasePaths(__file__).temporary_directory() as folder, self.assertRaises(OSError):
            launch_util.launch_process(
                ["unused"],
                title="test",
                mode=launch_util.base_cfg.ConsoleTerminalLaunchMode.MERGE,
                report_vram=False,
                hooks=launch_util.LaunchHooks(
                    spawn=spawn,
                    assign_job=fail_assignment,
                    kill_tree=stopped.append,
                    launch_options=fake_options,
                    temp_dir=Path(folder),
                    prune_temp=lambda: 0,
                ),
            )
        self.assertEqual(stopped, [42])
        self.assertEqual(waits, [10])

    def test_native_allocations_keep_estimate_separate_and_do_not_sum_repeated_buffers(self):
        with CasePaths(__file__).temporary_directory() as folder:
            log = Path(folder) / "server.log"
            log.write_text(
                "fit: projected to use 14000 MiB vs. 16000 MiB\n"
                "load: offloaded 66/66 layers to GPU\n"
                "reserve: ROCm0 compute buffer size = 164.02 MiB\n"
                "reserve: ROCm0 compute buffer size = 164.02 MiB\n",
                encoding="utf-8",
            )
            report = LlamaMonitor(log).allocation_report()
            self.assertEqual((report.projected_mb, report.available_before_mb), (14000, 16000))
            self.assertEqual((report.offloaded_layers, report.total_layers), (66, 66))
            self.assertEqual(len(report.buffer_lines), 1)
            self.assertIsNone(LlamaMonitor(Path(folder) / "missing.log").allocation_report().projected_mb)

    def test_gpu_report_returns_the_same_measured_snapshot_it_prints(self):
        before = gpu_memory.GpuMemorySnapshot(1024, 16384, 0)
        measured = gpu_memory.GpuMemorySnapshot(14336, 16384, 12288)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            report = gpu_memory.report_vram_usage("test", 42, before, poll=lambda _before, _pid: (measured, True))
        assert report is not None
        self.assertIs(report.measured, measured)
        self.assertTrue(report.stable)
        self.assertIn("GPU memory measured (stable)", output.getvalue())

    def test_ffprobe_failure_is_not_a_zero_duration(self):
        error = subprocess.CalledProcessError(1, ["ffprobe"])

        def fail(*_args, **_kwargs):
            raise error

        with self.assertRaises(subprocess.CalledProcessError):
            voice_model.duration(Path("missing.wav"), run=fail)

    def test_failed_silence_scan_does_not_write_cache(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            source = root / "missing.mp3"
            source.write_bytes(b"clip")
            cache = root / "cache.json"

            def fail(*_args):
                raise subprocess.CalledProcessError(1, ["ffmpeg"])

            with self.assertRaises(subprocess.CalledProcessError):
                split_from_csv._detect_silences(source, -30, 0.3, cache, detector=fail)
            self.assertFalse(cache.exists())

    def test_corrupt_transcripts_raise(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "subtitles.json"
            path.write_text("{invalid", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                voice_model.load_json(path)

    def test_spreadsheet_closes_after_import_failure(self):
        workbook = FakeWorkbook([FakeWorksheet([], error=RuntimeError("bad spreadsheet"))])
        loader = WorkbookLoader(workbook)
        with self.assertRaises(RuntimeError):
            voice_workflow._import_xlsx_transcripts(Path("transcripts.xlsx"), [], {}, loader=loader)
        self.assertTrue(workbook.closed)

    def test_archive_preserves_data_and_rejects_outside_root(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            source = root / "generated"
            source.mkdir()
            (source / "voice.txt").write_text("keep me", encoding="utf-8")
            archive_path(source, root, base_dir=root)
            archived = next((root / "trash").glob("*/generated-*"))
            self.assertEqual((archived / "voice.txt").read_text(encoding="utf-8"), "keep me")
            self.assertFalse(source.exists())
            with self.assertRaises(ValueError):
                archive_path(root.parent, root, base_dir=root)

    def test_trash_groups_by_day_without_creating_the_folder(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            first, second = trash_dir(base_dir=root), trash_dir(base_dir=root)
            self.assertEqual(first, second)
            self.assertFalse(first.exists())
            self.assertRegex(first.name, r"^\d{4}-\d{2}-\d{2}$")

    def test_archive_removes_an_empty_directory_without_a_trash_entry(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            source = root / "bin"
            source.mkdir()
            archive_path(source, root, base_dir=root)
            self.assertFalse(source.exists())
            self.assertFalse((root / "trash").exists())

    def test_rdna_baseline_uses_explicit_base_key(self):
        with CasePaths(__file__).temporary_directory() as folder:
            boosts = Path(folder) / "boosts"
            boosts.mkdir()
            (boosts / "release.json").write_text(json.dumps({"tip": "wrong", "base": "correct"}), encoding="utf-8")
            self.assertEqual(llamacpp_rdna_build._get_baseline_commit(boosts), "correct")

    @fixture_processes()
    def test_server_runner_prints_summary_in_its_own_process(self):
        with CasePaths(__file__).temporary_directory() as folder:
            marker = Path(folder) / "startup.ready"
            marker.touch()
            code = (
                "import sys; from pathlib import Path; from src.launchers.llamacpp import llamacpp_terminal as t; "
                "t.get_gpu_memory_snapshot=lambda: None; "
                "t.LlamaMonitor.print_summary=lambda self: print('allocation summary', flush=True); "
                "t.report_vram_usage=lambda *args: print('GPU summary', flush=True); "
                "sys.exit(t._run_server([sys.executable,'-c','import time; time.sleep(0.6)'],"
                "Path(sys.argv[1]),Path(sys.argv[2]),Path(sys.argv[1])/'server.log'))"
            )
            result = subprocess.run(
                [sys.executable, "-c", code, folder, str(marker)],
                cwd=project_cfg.BASE_DIR,
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            )
            self.assertEqual(result.stdout.splitlines(), ["allocation summary", "GPU summary"])
            self.assertFalse(marker.exists())
            report = json.loads((Path(folder) / "server.memory.json").read_text(encoding="utf-8"))
            self.assertIsNone(report["measured"])
            self.assertIsNone(report["native"]["projected_mb"])


if __name__ == "__main__":
    with timed("shared/launcher_behaviors"):
        unittest.main()
