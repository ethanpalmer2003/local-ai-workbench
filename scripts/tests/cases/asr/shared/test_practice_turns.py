"""Practice streaming, browser and gateway contracts without models, microphones or GPU access."""

import io
import subprocess
import unittest
from dataclasses import replace
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.models import api as models
from scripts.launchers.asr import selector, server
from scripts.launchers.asr.shared.streaming import live
from scripts.launchers.audiocpp import asr, asr_qwen3
from scripts.launchers.koboldcpp import kobold, kobold_lite
from scripts.tests.shared.model_free import fixture_processes


class _TurnsStub:
    def __init__(self, *, push_result: list[dict[str, object]] | None = None, push_error: Exception | None = None):
        self.push_result = push_result or [{"type": "speech_start"}]
        self.push_error = push_error
        self.pushes: list[bytes] = []
        self.closes: list[bool] = []
        self.started: list[bool] = []

    def start(self) -> None:
        self.started.append(True)

    def push(self, body: bytes) -> list[dict[str, object]]:
        self.pushes.append(body)
        if self.push_error is not None:
            raise self.push_error
        return self.push_result

    def poll(self) -> list[dict[str, object]]:
        return [{"type": "transcript.text.done", "text": "Bonjour"}]

    def close(self) -> None:
        self.closes.append(True)


class PracticeTurnTests(unittest.TestCase):
    def test_streaming_practice_engine_owns_the_audiocpp_server_beside_tts(self):
        engine = profile_cfg.AsrStartupEngine.QWEN3_AUDIOCPP
        self.assertTrue(live.supported(engine))
        self.assertEqual(selector.model(engine), Path(models.path("asr/audiocpp/qwen3-asr-1.7b-q8_0")))
        config = asr_qwen3.speech_config(speech_cfg.AUDIOCPP_VAD.server_port)
        self.assertEqual(config["models"][0]["family"], "qwen3_asr")
        self.assertEqual(config["models"][0]["mode"], "streaming")
        self.assertEqual(config["models"][-1]["id"], profile_cfg.LANGUAGE_PRACTICE.tts_model)

    @fixture_processes()
    def test_browser_capture_turn_and_reply_contract(self):
        for mode in ([], ["--asr"], ["--off"], ["--practice"], ["--cached"], ["--practice", "--cached"]):
            with self.subTest(mode=mode):
                result = subprocess.run(
                    [coding_clients.PI_CLIENT.runtime_cmd, str(Path(__file__).with_name("practice.cjs")), *mode],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_sessions_bound_frames_and_preserve_ownership(self):
        turns = _TurnsStub()
        sessions = live.Sessions(
            capabilities_provider=lambda _engine: {"asr": {"ready_languages": ["en", "fr"]}},
            turns_factory=lambda *_args, **_kwargs: turns,
        )
        try:
            token = sessions.request("/asr/live/start", b'{"language":"fr"}')["session"]
            with self.assertRaisesRegex(ValueError, "Already listening"):
                sessions.request("/asr/live/start", b"{}")
            with self.assertRaisesRegex(ValueError, "expired"):
                sessions.request("/asr/live/wrong/stop", b"")
            with self.assertRaisesRegex(ValueError, "complete"):
                sessions.request(f"/asr/live/{token}/audio", b"x")
            result = sessions.request(f"/asr/live/{token}/audio", bytes(2048))
            self.assertEqual(len(turns.pushes), 2)
            self.assertEqual(result["events"][-1]["text"], "Bonjour")
            sessions.request(f"/asr/live/{token}/stop", b"")
            self.assertEqual(len(turns.closes), 1)
        finally:
            sessions.close()
        self.assertEqual(len(turns.closes), 1)

    def test_failed_upload_closes_helper(self):
        turns = _TurnsStub(push_error=RuntimeError("backend died"))
        sessions = live.Sessions(
            capabilities_provider=lambda _engine: {"asr": {"ready_languages": ["en"]}},
            turns_factory=lambda *_args, **_kwargs: turns,
        )
        try:
            token = sessions.request("/asr/live/start", b"{}")["session"]
            with self.assertRaisesRegex(RuntimeError, "backend died"):
                sessions.request(f"/asr/live/{token}/audio", bytes(1024))
            self.assertIsNone(sessions.turns)
            self.assertEqual(len(turns.closes), 1)
        finally:
            sessions.close()

    def test_origin_and_payload_limits_precede_native_start(self):
        errors: list[tuple[int, str]] = []
        creates: list[bool] = []

        def send_error(_handler: object, status: int, message: str, _kind: str) -> None:
            errors.append((status, message))

        def create_turns(*_args: object, **_kwargs: object) -> _TurnsStub:
            creates.append(True)
            return _TurnsStub()

        sessions = live.Sessions(turns_factory=create_turns, send_error=send_error)
        try:
            for origin, length, expected in (("http://other.invalid", "2", 403), (None, "32769", 400)):
                headers = Message()
                headers["Host"] = "localhost:9999"
                headers["Content-Length"] = length
                if origin:
                    headers["Origin"] = origin
                handler = SimpleNamespace(headers=headers, rfile=io.BytesIO(b"{}"))
                sessions.route(handler, "POST", "/asr/live/start", profile_cfg.AsrStartupEngine.AUDIOCPP)
                self.assertEqual(errors[-1][0], expected)
                self.assertEqual(creates, [])
        finally:
            sessions.close()

    def test_both_gateways_share_live_routes_and_close_sessions(self):
        class LiveSessions:
            def __init__(self) -> None:
                self.routes: list[tuple[str, str]] = []
                self.closes: list[bool] = []

            def route(self, _handler: object, method: str, path: str, _engine: object) -> bool:
                self.routes.append((method, path))
                return True

            def close(self) -> None:
                self.closes.append(True)

        def serve(handler, *_args):
            instance = handler.__new__(handler)
            instance.path = "/asr/live/start"
            instance._forward("POST")

        for gateway in (server, kobold_lite):
            sessions = LiveSessions()
            if gateway is server:
                server.run_proxy(
                    profile_cfg.AsrStartupEngine.AUDIOCPP,
                    "127.0.0.1",
                    9999,
                    serve=serve,
                    sessions_factory=lambda _engine, current=sessions: current,
                )
            else:
                kobold_lite.run_proxy(serve=serve, sessions_factory=lambda _engine, current=sessions: current)
            self.assertEqual(len(sessions.routes), 1)
            self.assertEqual(len(sessions.closes), 1)

    def test_combined_server_skips_separate_kobold_tts(self):
        launches: list[tuple[object, ...]] = []
        service = replace(speech_cfg.KOBOLDCPP_SERVICE, transcription_engine=profile_cfg.AsrStartupEngine.AUDIOCPP)
        processes: list[tuple[str, subprocess.Popen[Any]]] = []

        def record_launch(*args: object, **_kwargs: object) -> None:
            launches.append(args)

        kobold._start_proxy_services(
            processes,
            "shared",
            service=service,
            audio_service=replace(speech_cfg.AUDIOCPP_SERVICE, enabled=False),
            image_service=replace(base_cfg.SDCPP_SERVICE, enabled=False),
            launch_module_fn=record_launch,
        )
        self.assertEqual(processes, [])
        self.assertEqual(launches, [])
        self.assertIs(selector.backend(profile_cfg.AsrStartupEngine.AUDIOCPP), asr)
        config = asr.speech_config(9999)
        self.assertEqual(
            [model["id"] for model in config["models"]], ["benchmark-asr", profile_cfg.LANGUAGE_PRACTICE.tts_model]
        )
        self.assertFalse(config["lazy_load"])
        self.assertEqual(profile_cfg.LANGUAGE_PRACTICE.asr_engine, profile_cfg.AsrStartupEngine.COHERE)
        self.assertEqual(speech_cfg.ASR_SERVICE.engine, profile_cfg.AsrStartupEngine.COHERE)

    def test_both_audiocpp_recognizers_share_the_server_that_speaks(self):
        for engine in profile_cfg.AUDIOCPP_ASR_ENGINES:
            with self.subTest(engine=engine.value):
                launches: list[tuple[object, ...]] = []
                service = replace(
                    speech_cfg.KOBOLDCPP_SERVICE,
                    transcription_engine=engine,
                    speech_engine=profile_cfg.KoboldcppSpeechStartupEngine.AUDIOCPP,
                )
                processes: list[tuple[str, subprocess.Popen[Any]]] = []

                def record_launch(
                    *args: object, target: list[tuple[object, ...]] = launches, **_kwargs: object
                ) -> None:
                    target.append(args)

                kobold._start_proxy_services(
                    processes,
                    "shared",
                    service=service,
                    audio_service=replace(speech_cfg.AUDIOCPP_SERVICE, enabled=False),
                    image_service=replace(base_cfg.SDCPP_SERVICE, enabled=False),
                    launch_module_fn=record_launch,
                )
                self.assertEqual(processes, [])
                self.assertEqual(launches, [])
            self.assertEqual(
                kobold_lite.speech_server(engine), f"http://127.0.0.1:{speech_cfg.AUDIOCPP_VAD.server_port}"
            )

    def test_a_recognizer_outside_audiocpp_keeps_its_own_speech_server(self):
        service = replace(speech_cfg.KOBOLDCPP_SERVICE, speech_engine=profile_cfg.KoboldcppSpeechStartupEngine.AUDIOCPP)
        self.assertEqual(
            kobold_lite.speech_server(profile_cfg.AsrStartupEngine.SPEECHCPP, service=service),
            f"http://127.0.0.1:{speech_cfg.AUDIOCPP_SERVICE.internal_port}",
        )
