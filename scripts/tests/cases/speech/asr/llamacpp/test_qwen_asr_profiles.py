"""Qwen ASR selection, supervision and API transcript contracts."""

import base64
import json
import unittest
from dataclasses import replace
from email.message import Message
from types import SimpleNamespace
from typing import Any

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.koboldcpp import kobold, kobold_lite
from scripts.launchers.shared.services.native import StartupSeams
from scripts.launchers.speech.asr import selector as transcription
from scripts.launchers.speech.asr.llamacpp import cohere_asr, gemma_audio, llama_audio
from scripts.launchers.speech.asr.llamacpp import qwen3_asr as qwen_asr
from scripts.tests.shared.http_fixtures import json_response


class QwenAsrProfiles(unittest.TestCase):
    def test_alternative_selects_separate_model_projector_and_keeps_kobold_whisper_unloaded(self):
        engine = profile_cfg.AsrStartupEngine.QWEN3_ASR
        service = replace(speech_cfg.KOBOLDCPP_SERVICE, transcription_engine=engine)
        self.assertTrue(transcription.external(engine))
        self.assertIs(transcription.backend(engine), qwen_asr)
        native = kobold.server_command(service=service)
        self.assertNotIn("--whispermodel", native)
        backend = llama_audio.LlamaAudioBackend(
            speech_cfg.QWEN3_ASR, alias=qwen_asr.BACKEND.alias, label=qwen_asr.BACKEND.label, device="Vulkan0"
        )
        command = backend.command()
        for flag, value in (
            ("-m", speech_cfg.QWEN3_ASR.model),
            ("--mmproj", speech_cfg.QWEN3_ASR.mmproj),
            ("--port", speech_cfg.QWEN3_ASR.port),
            ("--device", "Vulkan0"),
            ("--cache-type-k", "q8_0"),
            ("--cache-type-v", "q8_0"),
            ("-np", 1),
        ):
            self.assertEqual(command[command.index(flag) + 1], str(value))
        self.assertEqual(command[command.index("-fa") + 1], "on")
        self.assertNotEqual(speech_cfg.QWEN3_ASR.port, speech_cfg.KOBOLDCPP_KCPPS_ARGS["port"])

    def test_audio_backends_share_one_start_contract(self):
        for backend in (gemma_audio.BACKEND, qwen_asr.BACKEND, cohere_asr.BACKEND):
            self.assertIsInstance(backend, llama_audio.LlamaAudioBackend)
        self.assertEqual((gemma_audio.BACKEND.alias, gemma_audio.BACKEND.label), ("gemma-audio", "Gemma audio"))
        self.assertEqual((qwen_asr.BACKEND.alias, qwen_asr.BACKEND.label), ("qwen3-asr", "Qwen ASR"))
        self.assertEqual((cohere_asr.BACKEND.alias, cohere_asr.BACKEND.label), ("cohere-asr", "Cohere ASR"))
        for module in (gemma_audio, qwen_asr, cohere_asr):
            backend = llama_audio.LlamaAudioBackend(
                module.BACKEND.settings, alias=module.BACKEND.alias, label=module.BACKEND.label, device="Vulkan0"
            )
            command = backend.command()
            self.assertEqual(command[command.index("--alias") + 1], module.BACKEND.alias)

    def test_running_chat_session_preserved_and_matching_asr_reused(self):
        launches: list[tuple[object, ...]] = []

        def launch(*args: object, **_kwargs: object) -> None:
            launches.append(args)

        backend = llama_audio.LlamaAudioBackend(
            speech_cfg.QWEN3_ASR, alias=qwen_asr.BACKEND.alias, label=qwen_asr.BACKEND.label, device="Vulkan0"
        )
        seams = StartupSeams(
            llama_running=lambda: True,
            port_open=lambda _port: False,
            launch=launch,
            wait=lambda *_args, **_kwargs: None,
            stop=lambda *_args, **_kwargs: None,
            report=lambda *_args, **_kwargs: None,
        )
        self.assertIsNone(backend.start(lambda: True, lambda: True, seams=seams))
        self.assertEqual(launches, [])

    def test_transcription_text_strips_only_qwen_control_prefix(self):
        self.assertEqual(qwen_asr.clean_transcript("language English<asr_text>Hello."), "Hello.")
        self.assertEqual(qwen_asr.clean_transcript(" language French<asr_text>Un caf\u00e9."), "Un caf\u00e9.")
        self.assertEqual(qwen_asr.clean_transcript("<asr_text>Hello."), "Hello.")
        self.assertEqual(qwen_asr.clean_transcript("Language matters to me."), "Language matters to me.")

    def test_browser_json_converted_and_upstream_metadata_preserved(self):
        payload = {"audio_data": base64.b64encode(b"WAVE").decode(), "langcode": "fr", "prompt": "caf\u00e9"}
        calls: list[tuple[str, dict[str, Any]]] = []

        def transport(url: str, **kwargs: Any):
            calls.append((url, kwargs))
            return json_response({"text": "language French<asr_text>Un caf\u00e9.", "language": "fr"})

        body, content_type = qwen_asr.transcribe(json.dumps(payload).encode(), "application/json", transport=transport)
        self.assertEqual(json.loads(body), {"text": "Un caf\u00e9.", "language": "fr"})
        self.assertEqual(content_type, "application/json")
        self.assertEqual(calls[0][0], qwen_asr.url() + "/v1/audio/transcriptions")
        sent = calls[0][1]["data"]
        self.assertIn(b'name="language"\r\n\r\nfr', sent)
        self.assertIn("caf\u00e9".encode(), sent)

    def test_whisper_only_option_is_not_silently_ignored(self):
        with self.assertRaisesRegex(ValueError, "Whisper-specific"):
            qwen_asr.transcribe(
                json.dumps({"audio_data": base64.b64encode(b"WAVE").decode(), "suppress_non_speech": True}).encode(),
                "application/json",
            )

    def test_lite_uses_qwen_transcription_instead_of_chat_or_whisper_relay(self):
        def serve(handler, *_args):
            instance = handler.__new__(handler)
            instance.path, instance.headers = "/api/extra/transcribe", Message()
            instance.headers["Content-Type"] = "application/json"
            instance._forward("POST")

        received: list[tuple[bytes, str]] = []

        def transcribe(body: bytes, content_type: str, headers: dict[str, str] | None = None) -> tuple[bytes, str]:
            received.append((body, content_type))
            return b'{"text":"Hello"}', "application/json"

        sent: list[tuple[int, bytes, str]] = []
        relayed: list[tuple[object, ...]] = []

        def sender(_handler: object, status: int, body: bytes, content_type: str) -> None:
            sent.append((status, body, content_type))

        def relay(*args: object) -> None:
            relayed.append(args)

        service = replace(speech_cfg.KOBOLDCPP_SERVICE, transcription_engine=profile_cfg.AsrStartupEngine.QWEN3_ASR)
        kobold_lite.run_proxy(
            service=service,
            serve=serve,
            body_reader=lambda _handler: b"request",
            relay=relay,
            backend=SimpleNamespace(transcribe=transcribe),
            sender=sender,
        )
        self.assertEqual(received[0], (b"request", "application/json"))
        self.assertEqual(sent, [(200, b'{"text":"Hello"}', "application/json")])
        self.assertEqual(relayed, [])
