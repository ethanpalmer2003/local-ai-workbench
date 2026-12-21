"""The same safety contracts run against every reusable ASR server adapter.

Extend this matrix for reusable servers. Keep isolated/in-process policies separate.
"""

import time
import unittest
from pathlib import Path

from scripts.benchmarks.shared.resident_http import ResidentHttp
from scripts.config import launcher_base as base_cfg
from scripts.launchers.speech.asr import whispercpp as whisper
from scripts.launchers.speech.asr.llamacpp import cohere_asr, gemma_audio, qwen3_asr
from scripts.launchers.speech.asr.shared.resident_profiles import profiles
from scripts.tests.shared.backend_fixtures import startup_fixture
from scripts.tests.shared.paths import CasePaths

ADAPTERS = (
    (whisper, "WHISPERCPP_ASR"),
    (qwen3_asr, "QWEN3_ASR"),
    (cohere_asr, "LLAMACPP_COHERE_ASR"),
    (gemma_audio, "GEMMA_AUDIO_ASR"),
)


class StartupContracts(unittest.TestCase):
    def test_matching_healthy_sessions_are_reused(self):
        with CasePaths(__file__).temporary_directory() as folder:
            for adapter, key in ADAPTERS:
                with self.subTest(adapter=key), startup_fixture(adapter, key, Path(folder)) as fixture:
                    fixture.ready.value = True
                    self.assertIsNone(fixture.start())
                    self.assertEqual(fixture.launches, [])
                    self.assertEqual(fixture.kills, [])

    def test_mismatched_or_occupied_sessions_are_preserved(self):
        with CasePaths(__file__).temporary_directory() as folder:
            for adapter, key in ADAPTERS:
                for healthy in (True, False):
                    with (
                        self.subTest(adapter=key, healthy=healthy),
                        startup_fixture(adapter, key, Path(folder)) as fixture,
                    ):
                        fixture.ready.value = healthy
                        fixture.matching.value = False
                        fixture.occupied.value = True
                        expected = "does not match" if healthy else "occupied"
                        with self.assertRaisesRegex(RuntimeError, expected):
                            fixture.start()
                        self.assertEqual(fixture.launches, [])
                        self.assertEqual(fixture.kills, [])

    def test_successful_startup_and_failed_owned_startup_cleanup(self):
        with CasePaths(__file__).temporary_directory() as folder:
            for adapter, key in ADAPTERS:
                for succeeds in (True, False):
                    with (
                        self.subTest(adapter=key, succeeds=succeeds),
                        startup_fixture(adapter, key, Path(folder)) as fixture,
                    ):
                        if succeeds:
                            fixture.ready.responses = [False, True]
                            self.assertIs(fixture.start(), fixture.worker)
                            self.assertEqual(fixture.kills, [])
                            self.assertEqual(fixture.launches[0]["mode"], base_cfg.ConsoleTerminalLaunchMode.MERGE)
                            self.assertNotIn("kill_ports", fixture.launches[0])
                        else:
                            fixture.ready.responses = [False, RuntimeError("fixture probe failed")]
                            with self.assertRaisesRegex(RuntimeError, "fixture probe failed"):
                                fixture.start()
                            self.assertEqual(fixture.kills, [fixture.worker.pid])
                            self.assertEqual(fixture.worker.waits, [15])

    def test_exited_owned_process_is_reaped_without_killing_a_reused_pid(self):
        with CasePaths(__file__).temporary_directory() as folder:
            for adapter, key in ADAPTERS:
                with self.subTest(adapter=key), startup_fixture(adapter, key, Path(folder)) as fixture:
                    fixture.worker.returncode = 1
                    with self.assertRaisesRegex(RuntimeError, "exited during startup"):
                        fixture.start()
                    self.assertEqual(fixture.kills, [])
                    self.assertEqual(fixture.worker.waits, [15])

    def test_an_unpatched_health_probe_ends_quickly(self):
        with (
            CasePaths(__file__).temporary_directory() as folder,
            startup_fixture(whisper, "WHISPERCPP_ASR", Path(folder)) as fixture,
        ):
            started = time.monotonic()
            with self.assertRaises(TimeoutError):
                whisper.start(
                    settings=fixture.settings,
                    ready_probe=whisper.ready,
                    matching_probe=lambda: True,
                    seams=fixture.bounded_seams,
                )
            self.assertLess(time.monotonic() - started, 5)

    def test_isolated_sessions_never_replace_an_existing_listener(self):
        with CasePaths(__file__).temporary_directory() as folder:
            for name, (command, model) in profiles(
                19123,
                qwen_command=lambda: ["llama-server", "--port", "0"],
                cohere_command=lambda: ["llama-server", "--port", "0"],
            ).items():
                with self.subTest(engine=name):
                    launches: list[int] = []
                    stops: list[int] = []

                    def spawn(*_args: object, _launches: list[int] = launches, **_kwargs: object) -> object:
                        _launches.append(1)
                        return object()

                    def stop(*_args: object, _stops: list[int] = stops, **_kwargs: object) -> None:
                        _stops.append(1)

                    log = Path(folder) / f"{name}.log"
                    server = ResidentHttp(
                        command,
                        19123,
                        log,
                        model_identity=str(model),
                        llama_running=lambda: False,
                        port_open=lambda _port: True,
                        spawn=spawn,
                        stop_process=stop,
                    )
                    with self.assertRaisesRegex(RuntimeError, "occupied"), server.lifecycle as timer:
                        timer.prepare(server.start, combined=True)
                    self.assertEqual(launches, [])
                    self.assertEqual(stops, [])
                    self.assertFalse(log.exists())
