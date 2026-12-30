"""HTTP proxy behavior for the launcher stack, split from the framework smoke suite."""

import base64
import contextlib
import io
import json
import threading
import time
import unittest
import wave
from collections.abc import Callable
from dataclasses import replace
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import requests

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config.speech.both.audiocpp import server as audio_cfg
from scripts.launchers import proxy_util
from scripts.launchers.sdcpp import proxy as sdcpp_proxy
from scripts.launchers.sdcpp import server as sdcpp
from scripts.launchers.speech.both.audiocpp import (
    audiocpp,
    audiocpp_catalog,
    audiocpp_proxy,
    tts_proxy,
    tts_text_processing,
)
from scripts.shared.http_server import _server, request
from scripts.shared.image_formats import webp_bytes
from scripts.tests.shared.media_fixtures import PLACEHOLDER_PNG, wav_fixture
from scripts.tests.shared.paths import CasePaths


def capture_handler(run: Callable[..., None], *args: object, **kwargs: object) -> type[BaseHTTPRequestHandler]:
    """Run a proxy launcher with a serving collaborator that returns its handler class."""
    captured: list[type[BaseHTTPRequestHandler]] = []

    def serve(handler: type[BaseHTTPRequestHandler], *_args: object, **_kwargs: object) -> None:
        captured.append(handler)

    run(*args, serve=serve, **kwargs)
    return captured[0]


class ProxyHTTP(unittest.TestCase):
    def test_model_default_refresh_passes_selected_model_to_catalog(self):
        snapshot: dict[str, object] = {
            "selected_model": speech_cfg.AudiocppModel.FISH_DRAMA3_Q2.value,
            "packaged_defaults": {"request": {"temperature": 0.8}},
        }
        calls: list[tuple[object, object]] = []

        def runtime_defaults(service: object, model: object = None) -> dict[str, object]:
            calls.append((service, model))
            return snapshot

        model = speech_cfg.AudiocppModel.FISH_DRAMA3_Q2.value
        url = self._proxy_url(
            tts_proxy.run_tts_json_proxy, self.service, self.upstream_url, runtime_defaults=runtime_defaults
        )
        status, body, _ = request(url + f"/proxy/config?model={model}")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), snapshot)
        self.assertEqual(calls, [(self.service, model)])

    def test_comparison_catalog_is_served_locally(self):
        catalog = {"voices": [{"id": "voice-a", "available": True}], "models": []}
        url = self._proxy_url(
            tts_proxy.run_tts_json_proxy, self.service, self.upstream_url, comparison_catalog=lambda: catalog
        )
        status, body, _ = request(url + "/proxy/comparison-catalog")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), catalog)
        self.assertEqual(self.requests, [])

    def test_invalid_comparison_returns_400_without_generating_a_default(self):
        status, body, _ = request(
            self.audio_url + "/v1/audio/speech",
            {"input": "test", "model": "missing", "voice": "voice-a", "_comparison": True, "stream": False},
        )
        self.assertEqual(status, 400)
        self.assertIn("no fallback was used", body.decode())
        self.assertEqual(self.requests, [])

    def test_comparison_generates_wav_with_exact_voice_and_model(self):
        model = speech_cfg.AudiocppModel.BREEZE_TTS.value
        hooks = audiocpp_proxy.TransformHooks(
            service=self.service,
            clone_voices=("voice-a",),
            configured_models=lambda: [{"id": model, "installed": True, "clone": True}],
            resolve_voice_ref=lambda *_args, **_kwargs: ("voice-a.wav", "reference"),
            tone_state=self.tone_state,
        )
        url = self._proxy_url(
            tts_proxy.run_tts_json_proxy,
            self.service,
            self.upstream_url,
            transform=lambda payload: audiocpp_proxy.transform(payload, hooks=hooks),
        )
        status, body, _ = request(
            url + "/v1/audio/speech", {"input": "Hello", "model": model, "voice": "voice-a", "_comparison": True}
        )
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"RIFF"))
        forwarded = self.requests[-1]
        self.assertEqual(forwarded["model"], model)
        self.assertEqual(forwarded["voice"], "voice-a")
        self.assertEqual(forwarded["voice_ref"], "voice-a.wav")
        self.assertNotIn("_comparison", forwarded)

    def test_test_page_reads_current_proxy_defaults(self):
        """this route once walked the voice tree per voice and took 5.5 s. A generous bound still.

        catches that returning, without making
        the check a stopwatch.
        """
        started = time.perf_counter()
        status, body, _ = request(self.audio_url + "/proxy/config")
        self.assertLess(time.perf_counter() - started, 2.0, "/proxy/config answered slower than 2 s")
        data = json.loads(body)
        self.assertEqual(status, 200)
        preset = speech_cfg.AUDIOCPP_PROXY_MODEL_PRESETS.get(
            speech_cfg.AudiocppModel(speech_cfg.AUDIOCPP_SERVICE.model)
        )
        expected_buffer = (
            preset.playback_buffer_ms
            if preset and preset.playback_buffer_ms is not None
            else speech_cfg.AUDIOCPP_SERVICE.streaming.playback_buffer_ms
        )
        self.assertEqual(data["streaming"]["playback_buffer_ms"], expected_buffer)
        self.assertEqual(data["playback_note"], preset.playback_note if preset else "")
        self.assertEqual(data["streaming"]["pcm_sample_rate"], speech_cfg.AUDIOCPP_SERVICE.streaming.pcm_sample_rate)
        self.assertEqual(data["model"], speech_cfg.AUDIOCPP_SERVICE.model)

    def __init__(self, methodName: str = "runTest"):
        super().__init__(methodName)
        self.stack = contextlib.ExitStack()
        self.requests: list[dict[str, object]] = []
        self.image_dir = Path()
        self.sd_url = ""
        self.audio_url = ""
        self.upstream_url = ""
        self.service = replace(speech_cfg.AUDIOCPP_SERVICE, streaming_enabled=False)
        self.tone_state = tts_text_processing.ToneState()

    def _proxy_url(self, run: Callable[..., None], *args: object, **kwargs: object) -> str:
        handler = capture_handler(run, *args, **kwargs)
        return self.stack.enter_context(_server(handler))

    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.requests = []
        self.service = replace(speech_cfg.AUDIOCPP_SERVICE, streaming_enabled=False)
        self.tone_state = tts_text_processing.ToneState()
        calls = self.requests

        class Backend(BaseHTTPRequestHandler):
            def do_GET(self):
                proxy_util.send_bytes(self, 200, b'{"status":"ok"}', "application/json")

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
                calls.append(payload)
                if self.path == "/fail":
                    proxy_util.send_bytes(self, 422, b'{"error":"fixture failure"}', "application/json")
                elif self.path == "/v1/audio/speech":
                    proxy_util.send_bytes(self, 200, wav_fixture(), "audio/wav")
                else:
                    image = {"data": [{"b64_json": base64.b64encode(PLACEHOLDER_PNG).decode("ascii")}]}
                    proxy_util.send_bytes(self, 200, json.dumps(image).encode(), "application/json")

            def log_message(self, format: str, *args: object):
                pass

        self.upstream_url = self.stack.enter_context(_server(Backend))
        folder = self.stack.enter_context(CasePaths(__file__).temporary_directory())
        self.image_dir = Path(folder) / "images"
        self.sd_url = self._proxy_url(
            proxy_util.run_json_proxy,
            base_cfg.SDCPP_SERVICE,
            self.upstream_url,
            transform=sdcpp_proxy.transform,
            on_response=lambda response, raw: sdcpp.save_generated_images(
                response, raw, output_dir=self.image_dir, save_outputs=True
            ),
        )
        self.audio_url = self._proxy_url(
            tts_proxy.run_tts_json_proxy,
            self.service,
            self.upstream_url,
            transform=lambda payload: audiocpp_proxy.transform(
                payload, hooks=audiocpp_proxy.TransformHooks(service=self.service, tone_state=self.tone_state)
            ),
        )

    def test_image_generation_forwarding_and_saving(self):
        init_image = "data:image/png;base64,AA=="
        status, body, _ = request(
            self.sd_url + "/v1/images/generations",
            {
                "prompt": "a red cube",
                "model": "unknown",
                "steps": 1,
                "width": 256,
                "init_image": init_image,
                "strength": 0.6,
            },
        )
        self.assertEqual(status, 200)
        self.assertIn("data", json.loads(body))
        forwarded = self.requests[-1]
        self.assertEqual(forwarded["model"], base_cfg.SDCPP_SERVICE.model)
        self.assertEqual(forwarded["steps"], 1)
        self.assertEqual(forwarded["width"], 256)
        self.assertEqual(forwarded["size"], f"256x{speech_cfg.SDCPP_REQUEST_DEFAULTS['height']}")
        native = json.loads(str(forwarded["prompt"]).split("<sd_cpp_extra_args>")[1].split("</sd_cpp_extra_args>")[0])
        self.assertEqual(native["sample_params"]["sample_steps"], 1)
        self.assertEqual(native["init_image"], init_image)
        self.assertEqual(native["strength"], 0.6)
        self.assertEqual(
            native.get("negative_prompt", ""), speech_cfg.SDCPP_REQUEST_DEFAULTS.get("negative_prompt", "")
        )
        self.assertIn("a red cube", str(forwarded["prompt"]))
        self.assertEqual(
            forwarded.get("negative_prompt", ""), speech_cfg.SDCPP_REQUEST_DEFAULTS.get("negative_prompt", "")
        )
        files = list((self.image_dir / "nova3d").glob("*.webp"))
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].read_bytes(), webp_bytes(PLACEHOLDER_PNG))
        self.assertFalse(list(self.image_dir.glob("*.png")))

    def test_image_preload_is_not_saved_or_forwarded(self):
        self.assertEqual(
            request(self.sd_url + "/v1/images/generations", {"prompt": "cube", "_skip_save": True})[0], 200
        )
        self.assertNotIn("_skip_save", self.requests[-1])
        self.assertFalse(self.image_dir.exists())

    def test_image_invalid_json_returns_400(self):
        self.assertEqual(request(self.sd_url + "/v1/images/generations", b"{bad json")[0], 400)
        self.assertFalse(self.requests)

    def test_upstream_error_is_preserved(self):
        status, body, _ = request(self.sd_url + "/fail", {"prompt": "cube"})
        self.assertEqual(status, 422)
        self.assertIn("fixture failure", json.loads(body)["error"])

    def test_audio_default_voice_and_wav(self):
        """an unknown clone id falls back to the configured default, which may be empty."""
        status, body, content_type = request(
            self.audio_url + "/v1/audio/speech",
            {"input": "This is a short test.", "voice": "unknown", "model": "unknown"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(content_type, "audio/wav")
        with wave.open(io.BytesIO(body), "rb") as wav:
            self.assertGreater(wav.getnframes(), 0)
            self.assertEqual(wav.getframerate(), 16000)
        forwarded = self.requests[-1]
        self.assertEqual(forwarded["model"], speech_cfg.AUDIOCPP_SERVICE.model)
        self.assertEqual(forwarded["voice"], speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value)
        self.assertEqual(
            "voice_ref" in forwarded,
            bool(audiocpp_catalog.resolve_voice_ref(speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value)),
        )

    def test_audio_unicode_input_survives_logging_and_forwarding(self):
        text = "Hello, \u4e16\u754c."
        status, _, _ = request(self.audio_url + "/v1/audio/speech", {"input": text})
        self.assertEqual(status, 200)
        self.assertIn("\u4e16\u754c", str(self.requests[-1]["input"]))

    def test_audio_invalid_and_skipped_requests_do_not_stall_next_request(self):
        failed = False

        def read_body(handler: BaseHTTPRequestHandler) -> bytes:
            nonlocal failed
            if not failed:
                failed = True
                raise ValueError("invalid Content-Length")
            return proxy_util.read_request_body(handler)

        hooks = audiocpp_proxy.TransformHooks(service=self.service, tone_state=self.tone_state)
        url = self._proxy_url(
            tts_proxy.run_tts_json_proxy,
            self.service,
            self.upstream_url,
            transform=lambda payload: audiocpp_proxy.transform(payload, hooks=hooks),
            read_body=read_body,
        )
        self.assertEqual(request(url + "/v1/audio/speech", {"input": "bad read"})[0], 500)
        self.assertEqual(request(url + "/v1/audio/speech", b"{bad json")[0], 400)
        self.assertEqual(request(url + "/v1/audio/speech", {"input": ""})[0], 204)
        self.assertEqual(request(url + "/v1/audio/speech", {"input": "This request should succeed."})[0], 200)

    def test_health_get_passes_through_both_proxies(self):
        for url in (self.sd_url, self.audio_url):
            with self.subTest(proxy=url):
                self.assertEqual(request(url + "/health")[0], 200)

    def test_complete_wav_preserves_upstream_audio_bytes(self):
        status, body, content_type = request(
            self.audio_url + "/v1/audio/speech", {"input": "Hello", "stream": False, "response_format": "wav"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(content_type, "audio/wav")
        self.assertEqual(body, wav_fixture())

    def test_audio_stream_arrives_before_generation_finishes(self):
        finish = threading.Event()

        class StreamingBackend(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Content-Type", "audio/pcm")
                self.end_headers()
                self.wfile.write(b"first")
                self.wfile.flush()
                finish.wait(3)
                self.wfile.write(b"last")

            def log_message(self, format: str, *args: object):
                pass

        with _server(StreamingBackend) as upstream:
            hooks = audiocpp_proxy.TransformHooks(service=self.service, tone_state=self.tone_state)
            handler = capture_handler(
                tts_proxy.run_tts_json_proxy,
                self.service,
                upstream,
                transform=lambda payload: audiocpp_proxy.transform(payload, hooks=hooks),
            )
            with _server(handler) as proxy:
                body = json.dumps({"input": "Hello", "stream": True}).encode()
                try:
                    with requests.post(proxy + "/v1/audio/speech", data=body, timeout=2, stream=True) as response:
                        response.raise_for_status()
                        self.assertEqual(response.raw.read1(5), b"first")
                        self.assertFalse(finish.is_set())
                        finish.set()
                        self.assertEqual(response.raw.read(), b"last")
                finally:
                    finish.set()

    def test_streaming_transform_sets_native_response_format(self):
        service = replace(self.service, streaming_enabled=True)
        hooks = audiocpp_proxy.TransformHooks(service=service, tone_state=self.tone_state)
        result = audiocpp_proxy.transform({"input": "Hello"}, hooks=hooks)
        self.assertIsNotNone(result)
        assert result is not None
        payload = result
        self.assertTrue(payload["stream"])
        self.assertEqual(payload["response_format"], "pcm")
        options = payload["options"]
        assert isinstance(options, dict)
        self.assertEqual(options["text_chunk_mode"], "tag_aware")

        self.assertEqual(
            "voice_ref" in payload,
            bool(audiocpp_catalog.resolve_voice_ref(speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value)),
        )

    def test_vocal_event_toggle_is_independent_of_tones_and_audio_streaming(self):
        for streaming in (False, True):
            for enabled in (False, True):
                vocal_events = replace(tts_text_processing.BREEZE_VOCAL_EVENTS, enabled=enabled)
                tones = replace(tts_text_processing.BREEZE_TONES, tags_enabled=False, default_instruction="")
                hooks = audiocpp_proxy.TransformHooks(
                    service=self.service, tone_state=self.tone_state, vocal_events=vocal_events, tones=tones
                )
                with self.subTest(streaming=streaming, enabled=enabled):
                    result = audiocpp_proxy.transform(
                        {"input": "(giggle softly) Hello. (waves hello)", "stream": streaming}, hooks=hooks
                    )
                    assert result is not None
                    expected = "(giggles) Hello. waves hello" if enabled else "(giggle softly) Hello. (waves hello)"
                    self.assertEqual(result["input"], expected)

    def test_vocal_parenthetical_modes_preserve_known_events(self):
        """a known event is normalized to the vendor's tag, and other parentheticals follow the mode."""
        for mode, expected in (
            (tts_text_processing.BreezeParenMode.KEEP, "(laughs) (giggles) (waves hello)"),
            (tts_text_processing.BreezeParenMode.UNWRAP, "(laughs) (giggles) waves hello"),
            (tts_text_processing.BreezeParenMode.STRIP, "(laughs) (giggles) "),
        ):
            settings = replace(tts_text_processing.BREEZE_VOCAL_EVENTS, parentheticals=mode)
            self.assertEqual(
                tts_text_processing.filter_breeze_vocal_events("(laugh) (giggles) (waves hello)", settings=settings),
                expected,
            )
        settings = replace(
            tts_text_processing.BREEZE_VOCAL_EVENTS, parentheticals=tts_text_processing.BreezeParenMode.STRIP
        )
        self.assertIsNone(
            tts_text_processing.clean_text(
                {"input": "(waves hello)", "model": speech_cfg.AudiocppModel.BREEZE_TTS.value}, vocal_events=settings
            )[0]
        )

    def test_other_models_do_not_receive_breeze_text_rules(self):
        hooks = audiocpp_proxy.TransformHooks(service=self.service, tone_state=self.tone_state)
        for streaming in (False, True):
            with self.subTest(streaming=streaming):
                result = audiocpp_proxy.transform(
                    {
                        "input": '[Tone: happy] "Hello." (giggle softly)',
                        "model": speech_cfg.AudiocppModel.FISH_DRAMA3_Q2.value,
                        "stream": streaming,
                        "_tone_tag": "sad",
                    },
                    hooks=hooks,
                )
                assert result is not None
                payload = result
                self.assertEqual(payload["input"], '[Tone: happy] "Hello." (giggle softly)')
                self.assertNotIn("_tone_tag", payload)
                options = payload.get("options", {})
                assert isinstance(options, dict)
                self.assertNotIn("instruction", options)

    def test_streaming_tones_extract_inherit_and_preserve_explicit_options(self):
        service = replace(self.service, streaming_enabled=True)
        hooks = audiocpp_proxy.TransformHooks(service=service, tone_state=self.tone_state)
        for text, options, expected in (
            ("[Tone: cheerful] Hello!", {}, "cheerful"),
            ("Still happy.", {}, "cheerful"),
            ("[Tone: sad] Goodbye.", {"instruction": "whisper", "guidance_scale": 2}, "whisper"),
            ("Quiet now.", {}, "whisper"),
        ):
            result = audiocpp_proxy.transform({"input": text, "options": options}, hooks=hooks)
            assert result is not None
            payload = result
            spoken = payload["input"]
            request_options = payload["options"]
            assert isinstance(spoken, str) and isinstance(request_options, dict)
            self.assertNotIn("[Tone:", spoken)
            self.assertEqual(request_options["instruction"], expected)

            if "guidance_scale" in options:
                self.assertEqual(request_options["guidance_scale"], 2)

    def test_tone_switch_combinations_use_last_before_default(self):
        for tags in (True, False):
            for default in (True, False):
                settings = replace(
                    tts_text_processing.BREEZE_TONES, tags_enabled=tags, default_instruction="calm" if default else ""
                )
                state = tts_text_processing.ToneState()
                with self.subTest(tags=tags, default=default):
                    fallback = "calm" if default else ""
                    for text, expected in (
                        ("Hello.", fallback),
                        ("[Tone: happy] Hi!", "happy" if tags else fallback),
                        ("Again.", "happy" if tags else fallback),
                    ):
                        payload: dict[str, object] = {"input": text}
                        tts_text_processing.apply_breeze_tone(payload, tones=settings, state=state)
                        options = payload["options"]
                        spoken = payload["input"]
                        assert isinstance(options, dict) and isinstance(spoken, str)
                        self.assertEqual(options["instruction"], expected)
                        self.assertNotIn("[Tone:", spoken)
                    payload = {
                        "input": "Hello.",
                        "_tone_tag": "sad",
                        "options": {"instruction": "whisper", "guidance_scale": 3},
                    }
                    tts_text_processing.apply_breeze_tone(payload, tones=settings, state=state)
                    self.assertEqual(payload["options"], {"instruction": "whisper", "guidance_scale": 3})
                    self.assertNotIn("_tone_tag", payload)

    def test_forwarded_tone_is_ignored_when_tags_disabled(self):
        settings = replace(tts_text_processing.BREEZE_TONES, tags_enabled=False, default_instruction="calm")
        state = tts_text_processing.ToneState()
        state.last = "old tone"
        payload: dict[str, object] = {"input": "Hello.", "_tone_tag": "happy"}
        tts_text_processing.apply_breeze_tone(payload, tones=settings, state=state)
        options = payload["options"]
        assert isinstance(options, dict)
        self.assertEqual(options["instruction"], "calm")
        self.assertIsNone(state.last)

    def test_streaming_launch_reads_native_config_without_generating_a_copy(self):
        source = Path(base_cfg.AUDIOCPP_SERVER_ARGS["config"])
        original = audio_cfg.read(source)
        with CasePaths(__file__).temporary_directory() as folder:
            launched: list[list[str]] = []

            def launch_process(command: list[str], **_kwargs: object) -> object:
                launched.append(command)
                return object()

            audiocpp.launch(
                report_vram=False,
                launch_process_fn=launch_process,
                print_ready_fn=lambda *_args, **_kwargs: None,
                generated_root=Path(folder),
            )
            command = launched[0]
            runtime_path = Path(command[command.index("--config") + 1])
            runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
            self.assertEqual(runtime, original)
            self.assertEqual(runtime_path, Path(folder) / "shared" / "configs" / source.name)
            self.assertNotIn("{AI_ROOT}", runtime_path.read_text(encoding="utf-8"))
            self.assertEqual(audio_cfg.read(source), original)

    def test_streaming_defaults_preserve_explicit_request_options(self):
        settings = replace(
            speech_cfg.AUDIOCPP_SERVICE.streaming, stream_frames_per_event=16, stream_lookahead_margin=12
        )
        service = replace(self.service, streaming=settings, streaming_enabled=True)
        hooks = audiocpp_proxy.TransformHooks(service=service, tone_state=self.tone_state)
        result = audiocpp_proxy.transform({"input": "Hello", "options": {"stream_frames_per_event": 8}}, hooks=hooks)
        assert result is not None
        options = result["options"]
        assert isinstance(options, dict)
        self.assertEqual(options["stream_frames_per_event"], 8)
        self.assertEqual(options["stream_lookahead_margin"], 12)

    def test_explicit_buffered_request_overrides_streaming_default(self):
        service = replace(self.service, streaming_enabled=True)
        hooks = audiocpp_proxy.TransformHooks(
            service=service, tone_state=self.tone_state, clean_text=lambda *_args, **_kwargs: ("Hello", 0.0)
        )
        result = audiocpp_proxy.transform({"input": "Hello", "stream": False, "response_format": "wav"}, hooks=hooks)
        assert result is not None
        payload = result
        self.assertIs(payload["stream"], False)
        self.assertEqual(payload["response_format"], "wav")
        self.assertNotIn("stream_format", payload)
