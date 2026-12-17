"""Practice routing/lifecycle contracts without models, microphones or GPU access."""

import io
import json
import queue
import subprocess
import threading
import unittest
from dataclasses import replace
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.models import api as models
from scripts.config.shared import contexts
from scripts.launchers.asr import selector, server
from scripts.launchers.asr.shared.requests import parse
from scripts.launchers.asr.shared.streaming import live
from scripts.launchers.asr.shared.streaming.segment_stream import SegmentStream
from scripts.launchers.audiocpp import asr, asr_qwen3
from scripts.launchers.koboldcpp import kobold, kobold_lite
from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle
from scripts.tests.shared.model_free import fixture_processes
from scripts.tests.shared.process_fixtures import running_process


class _LifecycleStub:
    def __init__(self, groups: dict[str, str]):
        self.groups = groups
        self.modes: dict[str, str] = {}
        self.states: dict[str, str] = {}
        self.releases: list[str] = []

    def release(self, stage: str, **_kwargs: object) -> None:
        self.releases.append(stage)

    def snapshot(self) -> dict[str, object]:
        return {"stages": dict(self.modes), "events": []}


class _RuntimeStub:
    def __init__(self, groups: dict[str, str] | None = None):
        selected = groups or {stage: stage for stage in ("asr", "tts", "llm", "image", "video")}
        self.lifecycle = _LifecycleStub(selected)
        self.controls = SimpleNamespace(engine="engine")
        self.loads: list[str] = []

    def load(self, stage: str) -> None:
        self.loads.append(stage)

    def snapshot(self) -> dict[str, object]:
        return self.lifecycle.snapshot()


class _SessionsStub:
    def __init__(self):
        self.resets: list[str] = []

    def reset(self, engine: str) -> None:
        self.resets.append(engine)


class _BackendStub:
    def __init__(self, response: tuple[bytes, str]):
        self.response = response
        self.calls: list[tuple[bytes, str]] = []

    def transcribe(self, body: bytes, content_type: str) -> tuple[bytes, str]:
        self.calls.append((body, content_type))
        return self.response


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


class PracticeTests(unittest.TestCase):
    def test_chat_model_commands_use_allowlisted_model_and_refuse_browser_paths(self):
        from scripts.config.models import api as models
        from scripts.launchers.llamacpp import chat_models, language_practice

        allowed = {entry["id"] for entry in chat_models.catalog()}
        candidate = next(
            row
            for row in models.MODELS
            if row.label in allowed and row.path != speech_cfg.GEMMA_AUDIO_ASR.model and "mmproj" not in row.path.name
        )
        command = language_practice.chat_command(candidate.label, device="Vulkan0")
        self.assertEqual(command[command.index("-m") + 1], str(candidate.path))
        self.assertNotIn("--mmproj", command)
        self.assertEqual(command[command.index("-c") + 1], str(contexts.PRACTICE))
        self.assertEqual(command[command.index("-c") + 1], str(contexts.PRACTICE))
        with self.assertRaises(ValueError):
            chat_models.path("C:/arbitrary.gguf")

    def test_image_stage_maps_generation_requests_only_when_an_image_service_exists(self):
        from scripts.launchers.asr.shared.practice_runtime import PracticeRuntime

        runtime = PracticeRuntime.__new__(PracticeRuntime)
        runtime.start_image = None
        self.assertIsNone(runtime.stage_for("POST", "/v1/images/generations"))
        runtime.start_image = lambda: None
        self.assertEqual(runtime.stage_for("POST", "/v1/images/generations"), "image")
        self.assertIsNone(runtime.stage_for("GET", "/v1/images/generations"))
        self.assertEqual(runtime.stage_for("GET", "/props"), "llm")
        self.assertEqual(runtime.stage_for("GET", "/slots/0"), "llm")
        self.assertEqual(runtime.image_url(), f"http://127.0.0.1:{base_cfg.SDCPP_SERVICE.port}")

    def test_the_image_service_joins_the_lifecycle_only_when_supplied(self):
        from scripts.launchers.asr.shared.practice_runtime import PracticeRuntime
        from scripts.launchers.asr.shared.practice_selection import Selection

        controls = Selection(profile_cfg.AsrStartupEngine.GEMMA_AUDIO, "tts")
        runtime = PracticeRuntime.__new__(PracticeRuntime)
        runtime.controls, runtime.start_chat, runtime.no_tts = controls, lambda _model: None, False
        runtime.start_image = None

        def audio(_shared: bool) -> Service:
            return Service(lambda: None)

        plain = runtime.build(audio_service=audio)
        self.assertNotIn("image", plain.groups)
        runtime.start_image = lambda: None
        with_image = runtime.build(audio_service=audio)
        self.assertEqual(with_image.groups["image"], "image")
        self.assertEqual(with_image.models["image"], base_cfg.SDCPP_SERVICE.model)
        with_image.close()

    def test_the_image_relay_strips_the_browser_origin_before_forwarding(self):
        forwarded: list[tuple[object, ...]] = []

        def relay(*args: object, **_kwargs: object) -> None:
            forwarded.append(args)

        handler_type = type(
            "TestAsrProxyHandler",
            (server._AsrProxyHandler,),
            {"seams": server.ProxySeams(read_body=lambda _handler: b"{}", relay=relay)},
        )
        handler = handler_type.__new__(handler_type)
        handler.headers = Message()
        handler.headers["Origin"] = "http://127.0.0.1:5003"
        handler.headers["Content-Type"] = "application/json"
        handler.path = "/v1/images/generations"
        handler._relay(
            "POST", "/v1/images/generations", profile_cfg.AsrStartupEngine.AUDIOCPP, None, None, "http://127.0.0.1:1234"
        )
        sent = forwarded[0]
        self.assertEqual(sent[2], "http://127.0.0.1:1234/v1/images/generations")
        headers = cast(dict[str, str], sent[3])
        self.assertFalse(any(key.lower() == "origin" for key in headers))

    def test_the_comfyui_video_graph_carries_the_workspace_prompt(self):
        from scripts.launchers.asr.shared import comfyui_generation

        video = comfyui_generation._video_graph({"prompt": "waves rolling in", "seconds": 5})
        self.assertIn("waves rolling in", json.dumps(video))
        self.assertTrue(any(node["class_type"] == "SaveVideo" for node in video.values()))

    def test_the_comfyui_image_graph_loads_nova_with_separate_clips(self):
        from scripts.launchers.asr.shared import comfyui_generation

        graph = comfyui_generation.image_graph({"prompt": "a cube", "width": 512, "steps": 12})
        types = {node["class_type"] for node in graph.values()}
        self.assertTrue({"UnetLoaderGGUF", "DualCLIPLoaderGGUF", "VAELoader"} <= types)
        self.assertEqual(graph["1"]["inputs"]["unet_name"], comfyui_generation.NOVA_UNET)
        self.assertEqual(graph["10"]["inputs"]["steps"], 12)
        self.assertEqual(graph["9"]["inputs"]["width"], 512)

    def test_the_video_service_joins_the_lifecycle_only_when_supplied(self):
        from scripts.launchers.asr.shared.practice_runtime import PracticeRuntime
        from scripts.launchers.asr.shared.practice_selection import Selection

        controls = Selection(profile_cfg.AsrStartupEngine.GEMMA_AUDIO, "tts")
        runtime = PracticeRuntime.__new__(PracticeRuntime)
        runtime.controls, runtime.start_chat, runtime.no_tts = controls, lambda _model: None, False
        runtime.start_image = None
        runtime.start_comfyui = None

        def audio(_shared: bool) -> Service:
            return Service(lambda: None)

        plain = runtime.build(audio_service=audio)
        self.assertNotIn("video", plain.groups)
        runtime.start_comfyui = lambda: None
        with_comfyui = runtime.build(audio_service=audio)
        self.assertEqual(with_comfyui.groups["video"], "video")
        self.assertIsNotNone(runtime.video_url())
        runtime.start_comfyui = None
        self.assertIsNone(runtime.video_url())

    def test_supplied_image_service_joins_the_lifecycle_unloaded(self):
        from scripts.launchers.asr.shared.practice_runtime import PracticeRuntime
        from scripts.launchers.asr.shared.practice_selection import Selection

        controls = Selection(profile_cfg.AsrStartupEngine.GEMMA_AUDIO, "tts")
        runtime = PracticeRuntime.__new__(PracticeRuntime)
        runtime.controls, runtime.start_chat, runtime.no_tts = controls, lambda _model: None, False
        runtime.start_image = lambda: None
        lifecycle = runtime.build(audio_service=lambda _shared: Service(lambda: None))
        self.assertIn("image", lifecycle.groups)
        self.assertEqual(lifecycle.states["image"], "unloaded")
        self.assertEqual(runtime.stage_for("POST", "/v1/images/generations"), "image")
        self.assertIsNotNone(runtime.image_url())

    def test_stage_modes_cover_preload_load_on_first_per_request_evictable_and_unloaded(self):
        from scripts.launchers.asr.shared import stages as speech_stages

        process = running_process(pid=321)
        stops: list[object] = []
        manager = ServiceLifecycle({"chat": Service(lambda: process)}, {"llm": "chat"}, stop=stops.append)
        self.assertEqual(manager.modes["llm"], "load_on_first")
        runtime = SimpleNamespace(
            lifecycle=manager,
            controls=SimpleNamespace(engine="engine"),
            load=lambda stage: manager.ensure(stage),
            snapshot=manager.snapshot,
        )
        sessions = _SessionsStub()
        speech_stages.change(runtime, {"stage": "llm", "mode": "unloaded"}, sessions)
        self.assertEqual(manager.modes["llm"], "unloaded")
        with self.assertRaisesRegex(RuntimeError, "LLM is unloaded"):
            manager.ensure("llm")
        speech_stages.change(runtime, {"stage": "llm", "mode": "preload"}, sessions)
        self.assertEqual(manager.modes["llm"], "preload")
        self.assertEqual(manager.states["llm"], "loaded")
        speech_stages.change(runtime, {"stage": "llm", "mode": "load_on_first"}, sessions)
        self.assertEqual(manager.modes["llm"], "load_on_first")
        self.assertEqual(manager.states["llm"], "unloaded")
        with manager.use("llm"):
            pass
        self.assertEqual(manager.modes["llm"], "load_on_first")
        self.assertEqual(manager.states["llm"], "loaded")
        speech_stages.change(runtime, {"stage": "llm", "mode": "per_request"}, sessions)
        self.assertEqual(manager.modes["llm"], "per_request")
        self.assertEqual(manager.states["llm"], "unloaded")
        with manager.use("llm"):
            pass
        self.assertEqual(manager.modes["llm"], "per_request")
        self.assertEqual(manager.states["llm"], "unloaded")
        self.assertEqual(manager.active_stages["llm"], 0)
        speech_stages.change(runtime, {"stage": "llm", "mode": "evictable"}, sessions)
        self.assertEqual(manager.modes["llm"], "evictable")
        self.assertEqual(manager.states["llm"], "unloaded")
        with manager.use("llm"):
            pass
        self.assertEqual(manager.modes["llm"], "evictable")
        self.assertEqual(manager.states["llm"], "loaded")
        manager.close()

    def test_per_request_defers_a_session_until_its_next_request(self):
        process = running_process(pid=321)
        stops: list[object] = []
        manager = ServiceLifecycle({"audio": Service(lambda: process)}, {"asr": "audio"}, stop=stops.append)
        manager.modes["asr"] = "per_request"
        try:
            with manager.use("asr", "session_open"):
                pass
            self.assertEqual(manager.states["asr"], "loaded")
            with manager.use("asr"):
                pass
            self.assertEqual(manager.states["asr"], "unloaded")
        finally:
            manager.close()

    def test_video_stage_defaults_to_unloaded(self):
        manager = ServiceLifecycle({"video": Service(lambda: None)}, {"video": "video"})
        try:
            self.assertEqual(manager.modes["video"], "unloaded")
            with self.assertRaisesRegex(RuntimeError, "VIDEO is unloaded"):
                manager.ensure("video")
        finally:
            manager.close()

    def test_http_entry_runs_lifecycle_before_forwarding_a_cold_request(self):
        process = running_process(pid=123)
        starts: list[bool] = []
        stops: list[object] = []

        def start() -> object:
            starts.append(True)
            return process

        manager = ServiceLifecycle({"chat": Service(start)}, {"llm": "chat"}, stop=stops.append)
        runtime = SimpleNamespace(lifecycle=manager, stage_for=lambda method, path: "llm")
        routed: list[str] = []

        def serve(handler, *_args):
            instance = handler.__new__(handler)
            instance.path = "/v1/chat/completions"
            instance.headers = Message()
            instance._route_request = lambda method: routed.append(method)
            instance.do_POST()

        sessions = SimpleNamespace(route=lambda *_args: False, close=lambda: None, reset=lambda *_args: None)
        server.run_proxy(
            profile_cfg.AsrStartupEngine.AUDIOCPP,
            "127.0.0.1",
            9999,
            runtime=runtime,
            serve=serve,
            sessions_factory=lambda _engine: sessions,
        )
        manager.close()
        self.assertEqual(starts, [True])
        self.assertEqual(routed, ["POST"])
        self.assertEqual([row["phase"] for row in manager.events], ["startup_ready", "request"])

    def test_on_demand_services_split_timings_and_keep_other_shared_models(self):
        clock = [0.0]
        process = running_process(pid=123)
        starts: list[bool] = []
        unloads: list[str] = []
        stops: list[object] = []

        def start():
            starts.append(True)
            clock[0] += 10
            return process

        def load(_stage):
            clock[0] += 20

        def unload(stage):
            unloads.append(stage)

        service = Service(start, load, unload)
        manager = ServiceLifecycle(
            {"audio": service},
            {"asr": "audio", "tts": "audio"},
            models={"asr": "asr-q8.gguf", "tts": "supertonic-q8.gguf"},
            stop=stops.append,
            clock=lambda: clock[0],
        )
        self.assertEqual(starts, [])
        with manager.use("asr"):
            clock[0] += 3
        manager.ensure("tts")
        manager.release("asr")
        self.assertEqual(stops, [])
        self.assertEqual(manager.states["tts"], "loaded")
        self.assertEqual(unloads, ["asr"])
        manager.release("tts")
        self.assertEqual(stops, [process])
        self.assertEqual(starts, [True])
        phases = {row["phase"]: row for row in manager.events[:3]}
        self.assertEqual(phases["startup_ready"]["duration_ms"], 10000)
        self.assertEqual(phases["model_load"]["duration_ms"], 20000)
        self.assertEqual(phases["request"]["duration_ms"], 3000)
        self.assertTrue(phases["request"]["excludes_startup"])
        manager.models["asr"] = "different.gguf"
        self.assertEqual(phases["request"]["model"], "asr-q8.gguf")
        self.assertEqual(phases["model_load"]["model"], "asr-q8.gguf")

    def test_reused_services_cannot_be_unloaded_by_workspace(self):
        stops: list[object] = []
        service = Service(lambda: None)
        manager = ServiceLifecycle({"chat": service}, {"llm": "chat"}, stop=stops.append)
        manager.ensure("llm")
        with self.assertRaisesRegex(RuntimeError, "not owned"):
            manager.release("llm")
        manager.close()
        self.assertEqual(stops, [])
        self.assertEqual(manager.states["llm"], "external")

    def test_active_requests_block_unload_and_failures_remain_visible(self):
        process = running_process(pid=1)
        stops: list[object] = []
        manager = ServiceLifecycle({"chat": Service(lambda: process)}, {"llm": "chat"}, stop=stops.append)
        with manager.use("llm"), self.assertRaisesRegex(RuntimeError, "active"):
            manager.release("llm")
        manager.close()
        self.assertEqual(stops, [process])
        failed_stops: list[object] = []

        def fail(_stage: str) -> None:
            raise RuntimeError("synthetic model load failure")

        broken = Service(lambda: process, fail)
        failed = ServiceLifecycle({"audio": broken}, {"tts": "audio"}, stop=failed_stops.append)
        with self.assertRaisesRegex(RuntimeError, "synthetic"):
            failed.ensure("tts")
        self.assertEqual(failed.states["tts"], "failed")
        self.assertEqual(failed.events[-1]["phase"], "load_failed")
        failed.release("tts")
        self.assertEqual(failed_stops, [process])

    def test_unloading_tts_does_not_cancel_asr_capture(self):
        from scripts.launchers.asr.shared.lifecycle_http import _change

        runtime, sessions = _RuntimeStub(), _SessionsStub()
        _change("/workspace/lifecycle", {"stage": "tts", "mode": "unloaded"}, runtime, sessions)
        self.assertEqual(sessions.resets, [])
        self.assertEqual(runtime.lifecycle.releases, ["tts"])

    def test_combination_applies_modes_and_preloads_only_labeled_stages(self):
        from scripts.launchers.asr.shared import stages as speech_stages

        self.assertTrue(all("preload" not in name for name in speech_stages.COMBINATIONS))
        runtime, sessions = _RuntimeStub(), _SessionsStub()
        speech_stages.apply_combination(runtime, "llm_tts_evictable_image", sessions)
        self.assertEqual(
            runtime.lifecycle.modes,
            {
                "asr": "unloaded",
                "tts": "load_on_first",
                "llm": "load_on_first",
                "image": "evictable",
                "video": "unloaded",
            },
        )
        self.assertEqual(runtime.lifecycle.releases, ["asr", "tts", "llm", "image", "video"])
        self.assertEqual(runtime.loads, [])
        self.assertEqual(sessions.resets, [runtime.controls.engine])
        self.assertEqual(
            speech_stages.combination_picks("language_llm_tts_asr"),
            {
                "asr": profile_cfg.DEFAULT_ASR.value,
                "tts": profile_cfg.DEFAULT_MULTILINGUAL_TTS,
                "llm": profile_cfg.DEFAULT_MULTILINGUAL_LLM,
            },
        )
        self.assertEqual(
            speech_stages.combination_picks("llm_tts_asr"),
            {"asr": profile_cfg.DEFAULT_ASR.value, "tts": profile_cfg.DEFAULT_TTS, "llm": profile_cfg.DEFAULT_LLM},
        )
        preload_runtime, preload_sessions = _RuntimeStub(), _SessionsStub()
        speech_stages.apply_combination(preload_runtime, "llm_tts_preload_image", preload_sessions)
        self.assertEqual(preload_runtime.lifecycle.modes["image"], "preload")
        self.assertEqual(preload_runtime.lifecycle.releases, ["asr", "tts", "llm", "video"])
        self.assertEqual(preload_runtime.loads, ["image"])
        with self.assertRaisesRegex(ValueError, "Unknown combination"):
            speech_stages.apply_combination(runtime, "llm_tts_bogus", sessions)

    def test_video_stage_loads_through_the_same_change_route(self):
        from scripts.launchers.asr.shared.lifecycle_http import _change

        runtime, sessions = _RuntimeStub(), _SessionsStub()
        _change("/workspace/lifecycle", {"stage": "video", "mode": "preload"}, runtime, sessions)
        self.assertEqual(runtime.loads, ["video"])

    def test_practice_and_tests_have_one_html_without_duplicate_controls(self):
        from html.parser import HTMLParser

        from scripts.launchers.audiocpp import tts_proxy

        ids = []

        class Controls(HTMLParser):
            def handle_starttag(self, tag, attrs):
                ids.extend(value for name, value in attrs if name == "id")

        practice = tts_proxy.test_asset("/practice")
        tests = tts_proxy.test_asset("/test/")
        self.assertIsNotNone(practice)
        self.assertEqual(practice, tests)
        assert practice is not None
        html = practice[0].decode("utf-8")
        Controls().feed(html)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertNotIn("<iframe", html)
        self.assertNotIn("Type a greeting", html)
        self.assertNotIn('id="instructions"', html)
        self.assertIn('<div id="history" role="log" aria-live="polite"></div>', html)
        self.assertIn('<div id="workspace-options">', html)

        self.assertNotIn("detail-level", ids)
        self.assertNotIn("show-metrics", ids)
        self.assertIn("document.documentElement.dataset.view", html)
        self.assertNotIn("capture-stop", ids)
        self.assertIn('class="chat-layout"', html)
        self.assertIn('<link rel="stylesheet" href="/speech.css">', html)
        self.assertLess(html.index('<form id="form">'), html.index('id="conversation-history"'))
        stylesheet = tts_proxy.test_asset("/speech.css")
        self.assertIsNotNone(stylesheet)
        assert stylesheet is not None
        css = stylesheet[0].decode("utf-8")
        self.assertIn(".chat-layout { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr)", css)
        composer = html.split('<form id="form">', 1)[1].split("</form>", 1)[0]
        conversation = html.split('<section id="conversation-history"', 1)[1].split("</section>", 1)[0]
        self.assertIn('id="record"', composer)
        self.assertIn('id="upload-turns"', composer)
        self.assertNotIn('id="image-generate"', composer)
        self.assertNotIn('id="image-generate-send"', composer)
        self.assertIn("Replay WAV</label>", composer)
        self.assertNotIn("Replay WAV (turns)", html)
        self.assertIn("Message, text to speak or image prompt", composer)
        self.assertNotIn('id="clear"', composer)
        self.assertNotIn('id="save-conversation"', composer)
        self.assertIn('class="conversation-head"', conversation)
        self.assertIn('id="clear"', conversation)
        self.assertIn('id="save-conversation"', conversation)
        self.assertIn("Save conversation", conversation)
        self.assertIn('<details id="measurements">', html)
        for name in ("enable-asr", "enable-llm", "enable-tts", "enable-image", "measurements"):
            self.assertIn(name, ids)
        for rule in (
            "html[data-view=settings] .chat",
            "html[data-view=settings] :is(#enable-tts,#enable-llm,#enable-image)",
            "html[data-view=comparison] .chat",
            "html:not([data-view=practice]) :is(#language-settings,.language-pickers)",
            "html[data-view=settings] #media-test",
            "html[data-view=test] #media-test { display:none!important; }",
            "html[data-view=settings] #media-test .media-action",
            "html[data-view=settings] #image-choice { order:4; }",
            "html[data-view=settings] #video-choice { order:5; }",
        ):
            self.assertIn(rule, css)
        self.assertIn('<details id="language-settings">', html)
        self.assertNotIn("Adds language and correction guidance.", html)
        header = html.split('<header class="page-head">', 1)[1].split("</header>", 1)[0]
        self.assertIn('class="language-pickers"', header)
        for name in ("assistant-practice-toggle", "language", "learning-level", "correction-mode"):
            self.assertIn(f'id="{name}"', header)
        for name in ("enable-tts", "enable-llm", "enable-image", "speaker-picker", "speaker"):
            self.assertIn(f'id="{name}"', header)
        self.assertIn('id="enable-image" aria-pressed="true" aria-label="Image source: LLM response"', header)
        self.assertIn(">Image: LLM</button>", header)
        self.assertNotIn('id="enable-asr"', header)
        self.assertIn('id="enable-asr" aria-pressed="true" hidden', html)
        self.assertGreater(html.index('id="language-settings"'), html.index("</aside>"))
        self.assertGreater(html.index('id="measurements"'), html.index("</aside>"))
        self.assertGreater(html.index('id="comparison"'), html.index("</aside>"))
        self.assertIn("video-choice", ids)
        self.assertIn("video-prompt", ids)
        self.assertIn("media-test", ids)
        self.assertNotIn("image-prompt", ids)
        self.assertNotIn("image-result-figure", ids)
        self.assertNotIn("run-all-stages", html)
        self.assertNotIn("Run all enabled stages", html)
        self.assertGreater(html.index('id="image-choice"'), html.index("</aside>"))
        self.assertGreater(html.index('id="video-choice"'), html.index("</aside>"))
        image_backend = html.split('id="image-backend"', 1)[1].split("</select>", 1)[0]
        self.assertNotIn("comfyui-video", image_backend)

    def test_silence_before_send_is_a_bounded_session_option(self):
        from scripts.launchers.asr.shared.streaming import live

        self.assertEqual(live._vad_settings(900).silence_ms, 900)
        self.assertEqual(live._vad_settings().silence_ms, speech_cfg.AUDIOCPP_VAD.silence_ms)
        with self.assertRaises(ValueError):
            live._vad_settings(100)

    def test_shared_test_page_uses_actual_practice_tts_without_advertising_streaming(self):
        from scripts.launchers.asr.shared import http_api

        spec = {"id": profile_cfg.LANGUAGE_PRACTICE.tts_model, "family": "supertonic", "path": "selected.gguf"}
        defaults_calls: list[tuple[str, list[dict[str, object]] | None, str | None]] = []

        def defaults(service: Any, specs: list[dict[str, object]] | None = None, model: str | None = None):
            defaults_calls.append((service.model, specs, model))
            return {}

        result = http_api._workspace_defaults(spec_provider=lambda: spec, defaults_provider=defaults)
        self.assertEqual(defaults_calls[0][1], [spec])
        self.assertEqual(defaults_calls[0][0], profile_cfg.LANGUAGE_PRACTICE.tts_model)
        self.assertFalse(result["streaming_supported"])
        self.assertTrue(result["practice_gateway"])
        self.assertEqual(result["practice_url"], "/practice")

    def test_launcher_starts_only_gateway_without_eager_models(self):
        from scripts.launchers.workbench import actions

        runtime = SimpleNamespace(
            chat_url=lambda: "http://chat.invalid",
            speech_url=lambda: "http://speech.invalid",
            persist=lambda: None,
            close=lambda: None,
        )
        builds: list[bool] = []
        makes: list[bool] = []
        controls_calls: list[bool] = []

        def build(*_args: object) -> object:
            builds.append(True)
            return runtime

        def make(*_args: object) -> tuple[type, object]:
            makes.append(True)
            return type("Handler", (), {}), SimpleNamespace(close=lambda: None)

        def controls() -> object:
            controls_calls.append(True)
            return SimpleNamespace(engine="engine")

        seams = actions.ActionSeams(saved_controls=controls, practice_runtime=build, make_handler=make)
        try:
            actions._ensure_practice(seams=seams)
            self.assertEqual(builds, [True])
            self.assertEqual(makes, [True])
            self.assertEqual(controls_calls, [True])
            self.assertTrue(actions._practice_hosted())
        finally:
            actions._teardown_practice()

    def test_cohere_resident_upload_sets_native_model_identifier(self):
        from scripts.launchers.asr.shared.resident_backend import ResidentBackend
        from scripts.launchers.shared.transport.multipart import audio_upload

        body, kind = audio_upload(b"wave", {"language": "en"})
        calls: list[tuple[object, ...]] = []

        def post(*args: object) -> tuple[bytes, str]:
            calls.append(args)
            return b'{"text":"hello"}', "application/json"

        ResidentBackend(speech_cfg.COHERE_ASR).transcribe(body, kind, post=post)
        payload = cast(bytes, calls[0][1])
        self.assertIn(b"benchmark-asr", payload)

    def test_nemotron_file_upload_uses_streaming_model_transport(self):
        class Stream:
            def __init__(self) -> None:
                self.events: queue.Queue[dict[str, object]] = queue.Queue()
                self.done = threading.Event()
                self.finished: list[bool] = []
                self.closed: list[bool] = []

            def start(self) -> None:
                pass

            def send(self, _data: bytes) -> None:
                pass

            def finish(self) -> None:
                self.finished.append(True)

            def close(self) -> None:
                self.closed.append(True)

        stream = Stream()
        stream.events.put({"type": "transcript.text.done", "text": "Hello"})
        import numpy as np

        samples = np.zeros(512, dtype=np.float32)
        from scripts.launchers.shared.transport.multipart import audio_upload

        body, content_type = audio_upload(b"dummy", {"language": "en"})
        urls: list[str] = []

        def factory(url: str, **_kwargs: object) -> Stream:
            urls.append(url)
            return stream

        data, kind = asr.transcribe(
            body,
            content_type,
            decode=lambda _audio: (samples, 16000),
            resample=lambda values, _rate: values,
            stream_factory=factory,
        )
        self.assertIn("/v1/audio/transcriptions/live?", urls[0])
        self.assertEqual(json.loads(data), {"text": "Hello"})
        self.assertEqual(kind, "application/json")
        self.assertEqual(stream.finished, [True])
        self.assertEqual(stream.closed, [True])

    def test_segment_decoding_waits_for_vad_end_and_emits_final_text(self):
        backend = _BackendStub((b'{"text":"Bonjour"}', "application/json"))
        stream = SegmentStream(backend, "fr")
        stream.start()
        stream.send(bytes(2048))
        self.assertEqual(backend.calls, [])
        stream.finish()
        self.assertTrue(stream.done.wait(2))
        event = stream.events.get_nowait()
        self.assertEqual(event["type"], "transcript.text.done")
        self.assertEqual(event["text"], "Bonjour")
        self.assertEqual(len(backend.calls), 1)
        request = parse(*backend.calls[0])
        self.assertEqual(request.language, "fr")
        self.assertTrue(request.audio.startswith(b"RIFF"))
        stream.close()

    def test_segment_failures_and_buffer_limit_are_explicit(self):
        backend = _BackendStub((b'{"text":""}', "application/json"))
        stream = SegmentStream(backend, "en")
        with self.assertRaisesRegex(RuntimeError, "buffer limit"):
            stream.send(bytes(16000 * 2 * 33))
        stream.send(bytes(1024))
        stream.finish()
        self.assertTrue(stream.done.wait(2))
        self.assertEqual(stream.events.get_nowait()["type"], "error")
        stream.close()

    def test_all_selected_alternatives_have_automatic_turn_routes(self):
        for engine in (
            profile_cfg.AsrStartupEngine.SPEECHCPP,
            profile_cfg.AsrStartupEngine.WHISPER_VULKAN,
            profile_cfg.AsrStartupEngine.PARAKEET_V3,
        ):
            self.assertTrue(live.supported(engine))
            self.assertTrue(selector.model(engine).suffix in (".gguf", ".bin"))
        self.assertFalse(live.supported(profile_cfg.AsrStartupEngine.QWEN3_ASR))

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


if __name__ == "__main__":
    unittest.main()
