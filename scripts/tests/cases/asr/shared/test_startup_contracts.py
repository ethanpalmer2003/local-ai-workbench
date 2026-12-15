"""The same safety contracts run against every reusable ASR server adapter.

Extend this matrix for reusable servers. Keep isolated/in-process policies separate.
"""

import time
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.benchmarks.shared.resident_http import ResidentHttp
from scripts.config import launcher_base as base_cfg
from scripts.launchers.asr import whispercpp as whisper
from scripts.launchers.asr.llamacpp import gemma_audio, qwen3_asr
from scripts.launchers.asr.shared.resident_profiles import profiles
from scripts.launchers.runtime import gpu_selection
from scripts.tests.shared.backend_fixtures import startup_fixture
from scripts.tests.shared.paths import CasePaths

ADAPTERS = ((whisper, "WHISPERCPP_ASR"), (qwen3_asr, "QWEN3_ASR"), (gemma_audio, "GEMMA_AUDIO_ASR"))


class StartupContracts(unittest.TestCase):
    def setUp(self) -> None:
        """Model-free command building uses a fixed device id instead of a native probe."""
        patcher = patch.object(gpu_selection, "discrete_device_id", return_value="Vulkan0")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_matching_healthy_sessions_are_reused(self):
        with CasePaths(__file__).temporary_directory() as folder:
            for adapter, key in ADAPTERS:
                with self.subTest(adapter=key), startup_fixture(adapter, key, Path(folder)) as fixture:
                    fixture.ready.side_effect = None
                    fixture.ready.return_value = True
                    self.assertIsNone(adapter.start())
                    fixture.launch.assert_not_called()
                    fixture.stop.assert_not_called()

    def test_mismatched_or_occupied_sessions_are_preserved(self):
        with CasePaths(__file__).temporary_directory() as folder:
            for adapter, key in ADAPTERS:
                for healthy in (True, False):
                    with (
                        self.subTest(adapter=key, healthy=healthy),
                        startup_fixture(adapter, key, Path(folder)) as fixture,
                    ):
                        fixture.ready.side_effect = None
                        fixture.ready.return_value = healthy
                        fixture.matching.return_value = False
                        fixture.occupied.return_value = True
                        expected = "does not match" if healthy else "occupied"
                        with self.assertRaisesRegex(RuntimeError, expected):
                            adapter.start()
                        fixture.launch.assert_not_called()
                        fixture.stop.assert_not_called()

    def test_successful_startup_and_failed_owned_startup_cleanup(self):
        with CasePaths(__file__).temporary_directory() as folder:
            for adapter, key in ADAPTERS:
                for succeeds in (True, False):
                    with (
                        self.subTest(adapter=key, succeeds=succeeds),
                        startup_fixture(adapter, key, Path(folder)) as fixture,
                    ):
                        if succeeds:
                            self.assertIs(adapter.start(), fixture.worker)
                            fixture.stop.assert_not_called()
                            self.assertEqual(
                                fixture.launch.call_args.kwargs["mode"], base_cfg.ConsoleTerminalLaunchMode.MERGE
                            )
                            self.assertNotIn("kill_ports", fixture.launch.call_args.kwargs)
                        else:
                            fixture.ready.side_effect = [False, RuntimeError("fixture probe failed")]
                            with self.assertRaisesRegex(RuntimeError, "fixture probe failed"):
                                adapter.start()
                            fixture.stop.assert_called_once_with(fixture.worker.pid)
                            fixture.worker.wait.assert_called_once_with(timeout=15)

    def test_exited_owned_process_is_reaped_without_killing_a_reused_pid(self):
        with CasePaths(__file__).temporary_directory() as folder:
            for adapter, key in ADAPTERS:
                with self.subTest(adapter=key), startup_fixture(adapter, key, Path(folder)) as fixture:
                    fixture.worker.returncode = 1
                    with self.assertRaisesRegex(RuntimeError, "exited during startup"):
                        adapter.start()
                    fixture.stop.assert_not_called()
                    fixture.worker.wait.assert_called_once_with(timeout=15)

    def test_an_unpatched_health_probe_ends_quickly(self):
        with (
            CasePaths(__file__).temporary_directory() as folder,
            startup_fixture(whisper, "WHISPERCPP_ASR", Path(folder)) as fixture,
        ):
            fixture.ready.side_effect = None
            fixture.ready.return_value = False
            started = time.monotonic()
            with self.assertRaises(TimeoutError):
                whisper.start()
            self.assertLess(time.monotonic() - started, 5)

    def test_isolated_sessions_never_replace_an_existing_listener(self):
        with CasePaths(__file__).temporary_directory() as folder:
            for name, (command, model) in profiles(19123).items():
                with (
                    self.subTest(engine=name),
                    patch(
                        "scripts.benchmarks.shared.resident_http.launch_util.llama_server_running", return_value=False
                    ),
                    patch("scripts.benchmarks.shared.resident_http.launch_util.port_listening", return_value=True),
                    patch("scripts.benchmarks.shared.resident_http.subprocess.Popen") as launch,
                    patch("scripts.benchmarks.shared.resident_http.stop_owned") as stop,
                ):
                    log = Path(folder) / f"{name}.log"
                    server = ResidentHttp(command, 19123, log, model_identity=str(model))
                    with self.assertRaisesRegex(RuntimeError, "occupied"), server.lifecycle as timer:
                        timer.prepare(server.start, combined=True)
                    launch.assert_not_called()
                    stop.assert_not_called()
                    self.assertFalse(log.exists())
