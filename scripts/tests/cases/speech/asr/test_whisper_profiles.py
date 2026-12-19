"""External Whisper routing, startup safety and native request compatibility."""

import base64
import json
import unittest
from dataclasses import replace
from email import policy
from email.message import Message
from email.parser import BytesParser
from types import SimpleNamespace
from typing import Any

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.koboldcpp import kobold, kobold_lite
from scripts.launchers.speech.asr import whispercpp as whisper
from scripts.tests.shared.http_fixtures import json_response


class WhisperProfiles(unittest.TestCase):
    def test_external_cli_refuses_an_existing_kobold_session_before_starting_whisper(self):
        service = replace(speech_cfg.KOBOLDCPP_SERVICE, transcription_engine=None)
        starts: list[tuple[object, ...]] = []

        def start(*args: object, **_kwargs: object) -> None:
            starts.append(args)

        with self.assertRaisesRegex(RuntimeError, "occupied"):
            kobold.main(
                ["--transcription-engine", "whispercpp-vulkan-fa"],
                service=service,
                busy_fn=lambda _port: True,
                start_kobold_fn=start,
            )
        self.assertEqual(starts, [])

    def test_external_profile_omits_embedded_model_and_selects_current_vulkan_flash(self):
        service = replace(
            speech_cfg.KOBOLDCPP_SERVICE, transcription_engine=profile_cfg.AsrStartupEngine.WHISPER_VULKAN
        )
        native = kobold.server_command(service=service)
        self.assertNotIn("--whispermodel", native)
        standalone = whisper.command(replace(speech_cfg.WHISPERCPP_ASR, device=0))
        self.assertEqual(standalone[0], str(speech_cfg.WHISPERCPP_ASR.exe))
        self.assertEqual(standalone[standalone.index("-m") + 1], str(speech_cfg.WHISPERCPP_ASR.model))
        self.assertIn("-fa", standalone)
        self.assertNotIn("-nfa", standalone)
        self.assertNotIn("-ng", standalone)

    def test_browser_audio_language_prompt_and_suppression_survive_conversion(self):
        audio = b"RIFF\x00\x01\xffWAVE"
        request = {
            "audio_data": "data:audio/wav;base64," + base64.b64encode(audio).decode(),
            "langcode": " FR ",
            "prompt": "un caf\u00e9",
            "suppress_non_speech": True,
        }
        body, content_type = whisper.transcription_body(json.dumps(request).encode(), "application/json")
        message = BytesParser(policy=policy.default).parsebytes(
            f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode() + body
        )
        values = {
            part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
            for part in message.iter_parts()
        }
        self.assertEqual(values["file"], audio)
        self.assertEqual(values["language"], b"fr")
        self.assertEqual(values["prompt"], "un caf\u00e9".encode())
        self.assertEqual(values["suppress_non_speech"], b"true")
        self.assertEqual(values["response_format"], b"json")

    def test_invalid_audio_is_rejected_and_openai_multipart_is_preserved(self):
        for payload in ([], {}, {"audio_data": "!bad!"}, {"audio_data": "data:audio/wav;base64,"}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                whisper.transcription_body(json.dumps(payload).encode(), "application/json")
        self.assertEqual(
            whisper.transcription_body(b"upload", "multipart/form-data; boundary=abc"),
            (b"upload", "multipart/form-data; boundary=abc"),
        )

    def test_lite_transcription_uses_external_endpoint_and_replaces_content_type(self):
        def serve(handler, *_args):
            instance = handler.__new__(handler)
            instance.path = "/api/extra/transcribe"
            instance.headers = Message()
            instance.headers["content-type"] = "application/json"
            instance.headers["Authorization"] = "Bearer local-test"
            instance._forward("POST")

        payload = json.dumps({"audio_data": base64.b64encode(b"WAVE").decode(), "langcode": "en"}).encode()
        calls: list[tuple[str, dict[str, Any]]] = []

        def transport(url: str, **kwargs: Any):
            calls.append((url, kwargs))
            return json_response({"text": "Hello"})

        def transcribe(body: bytes, content_type: str, headers: dict[str, str] | None = None) -> tuple[bytes, str]:
            return whisper.transcribe(body, content_type, headers, transport=transport)

        sent: list[tuple[int, bytes, str]] = []

        def sender(_handler: object, status: int, body: bytes, content_type: str) -> None:
            sent.append((status, body, content_type))

        service = replace(
            speech_cfg.KOBOLDCPP_SERVICE, transcription_engine=profile_cfg.AsrStartupEngine.WHISPER_VULKAN
        )
        kobold_lite.run_proxy(
            service=service,
            serve=serve,
            body_reader=lambda _handler: payload,
            relay=lambda *_args: None,
            backend=SimpleNamespace(transcribe=transcribe),
            sender=sender,
        )
        url, options = calls[0]
        headers = options["headers"]
        self.assertEqual(url, whisper.url() + "/inference")
        self.assertTrue(headers["Content-Type"].startswith("multipart/form-data; boundary="))
        self.assertEqual(headers["Authorization"], "Bearer local-test")
        self.assertEqual(sent[0][0], 200)
        self.assertEqual(json.loads(sent[0][1]), {"text": "Hello"})
        self.assertEqual(sent[0][2], "application/json")

    def test_lite_advertises_external_transcription_only_when_ready(self):
        def serve(handler, *_args):
            instance = handler.__new__(handler)
            instance.path, instance.headers = "/api/extra/version", Message()
            instance._forward("GET")

        for ready in (True, False):
            sent: list[tuple[int, bytes, str]] = []

            def sender(
                _handler: object,
                status: int,
                body: bytes,
                content_type: str,
                _sent: list[tuple[int, bytes, str]] = sent,
            ) -> None:
                _sent.append((status, body, content_type))

            service = replace(
                speech_cfg.KOBOLDCPP_SERVICE, transcription_engine=profile_cfg.AsrStartupEngine.WHISPER_VULKAN
            )
            backend = SimpleNamespace(ready=lambda _value=ready: _value)

            def getter(_url: str, **_kwargs: object):
                return json_response({"transcribe": False, "llm": True, "tts": False})

            with self.subTest(ready=ready):
                kobold_lite.run_proxy(service=service, serve=serve, backend=backend, sender=sender, getter=getter)
                self.assertEqual(json.loads(sent[0][1]), {"transcribe": ready, "llm": True, "tts": False})
