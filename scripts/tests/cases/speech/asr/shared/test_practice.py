"""Practice routing/lifecycle contracts without models, microphones or GPU access."""

import json
import queue
import threading
import unittest
from email.message import Message
from types import SimpleNamespace
from typing import Any, cast

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config.models import api as models
from scripts.config.shared import contexts
from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle
from scripts.launchers.speech.asr import selector, server
from scripts.launchers.speech.asr.shared.requests import parse
from scripts.launchers.speech.asr.shared.streaming import live
from scripts.launchers.speech.asr.shared.streaming.segment_stream import SegmentStream
from scripts.launchers.speech.both.audiocpp import asr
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
        selected = groups or {stage: stage for stage in ("asr", "tts", "llm", "image", "videogen")}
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


def _practice_runtime():
    from scripts.launchers.speech.asr.shared.practice_runtime import PracticeRuntime
    from scripts.launchers.speech.asr.shared.practice_selection import Selection

    controls = Selection(profile_cfg.AsrStartupEngine.GEMMA_AUDIO, "tts")
    runtime = PracticeRuntime.__new__(PracticeRuntime)
    runtime.controls, runtime.start_chat, runtime.no_tts = controls, lambda _model: None, False
    runtime.start_image = None
    runtime.start_comfyui = None
    return runtime


def _audio_service(_shared: bool) -> Service:
    return Service(lambda: None)


class PracticeTests(unittest.TestCase):
    def test_chat_model_commands_use_allowlisted_model_and_refuse_browser_paths(self):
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
        self.assertEqual(command[command.index("--reasoning") + 1], "off")
        self.assertEqual(command[command.index("--reasoning-budget") + 1], "0")
        self.assertIn("--no-reasoning-preserve", command)
        with self.assertRaises(ValueError):
            chat_models.path("C:/arbitrary.gguf")

    def test_image_stage_maps_generation_requests_only_when_an_image_service_exists(self):
        from scripts.launchers.speech.asr.shared.practice_runtime import PracticeRuntime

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
        runtime = _practice_runtime()
        plain = runtime.build(audio_service=_audio_service)
        self.assertNotIn("image", plain.groups)
        runtime.start_image = lambda: None
        with_image = runtime.build(audio_service=_audio_service)
        self.assertEqual(with_image.groups["image"], "sdcpp")
        self.assertEqual(with_image.owners["tts"], "audiocpp")
        self.assertEqual(with_image.models["image"], base_cfg.SDCPP_SERVICE.model)
        self.assertIsNone(with_image.services["sdcpp"].load)
        with_image.close()

    def test_the_image_service_load_waits_for_the_model_warmup(self):
        runtime = _practice_runtime()
        runtime.start_image = lambda: None
        calls: list[bool] = []
        runtime.load_image = lambda: calls.append(True)
        lifecycle = runtime.build(audio_service=_audio_service)
        service = lifecycle.services["sdcpp"]
        self.assertIsNotNone(service.load)
        assert service.load is not None
        service.load("image")
        self.assertEqual(calls, [True])
        lifecycle.close()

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
        from scripts.launchers.speech.asr.shared import comfyui_generation

        video = comfyui_generation._video_graph({"prompt": "waves rolling in", "seconds": 5})
        self.assertIn("waves rolling in", json.dumps(video))
        self.assertTrue(any(node["class_type"] == "SaveVideo" for node in video.values()))

    def test_the_comfyui_minimax_video_graph_carries_the_workspace_prompt(self):
        from scripts.launchers.speech.asr.shared import comfyui_generation

        graph = comfyui_generation._minimax_h3_video_graph({"prompt": "turning leaves", "width": 512})
        self.assertIn("turning leaves", json.dumps(graph))
        self.assertEqual(graph["8"]["inputs"]["width"], 512)
        self.assertTrue(any(node["class_type"] == "SaveVideo" for node in graph.values()))

    def test_the_comfyui_image_graph_loads_nova_with_separate_clips(self):
        from scripts.launchers.speech.asr.shared import comfyui_generation

        graph = comfyui_generation.image_graph({"prompt": "a cube", "width": 512, "steps": 12})
        types = {node["class_type"] for node in graph.values()}
        self.assertTrue({"UnetLoaderGGUF", "DualCLIPLoaderGGUF", "VAELoader"} <= types)
        self.assertEqual(graph["1"]["inputs"]["unet_name"], comfyui_generation.NOVA_UNET)
        self.assertEqual(graph["10"]["inputs"]["steps"], 12)
        self.assertEqual(graph["9"]["inputs"]["width"], 512)

    def test_the_comfyui_flux3_and_qwen_graphs_load_gguf_components(self):
        from scripts.launchers.speech.asr.shared import comfyui_generation

        flux3 = comfyui_generation._flux3_image_graph({"prompt": "a cube", "width": 512})
        flux_types = {node["class_type"] for node in flux3.values()}
        self.assertTrue({"UnetLoaderGGUF", "CLIPLoaderGGUF", "VAELoader", "Flux2Scheduler"} <= flux_types)
        self.assertEqual(flux3["1"]["inputs"]["unet_name"], comfyui_generation.FLUX3_UNET)
        self.assertEqual(flux3["2"]["inputs"]["type"], "flux3")
        self.assertEqual(flux3["6"]["inputs"]["steps"], 16)
        qwen = comfyui_generation._qwen21_image_graph({"prompt": "a cube", "width": 512})
        self.assertEqual(qwen["1"]["inputs"]["unet_name"], comfyui_generation.QWEN21_UNET)
        self.assertEqual(qwen["2"]["inputs"]["type"], "qwen_image")
        self.assertEqual(qwen["10"]["inputs"]["steps"], 8)
        self.assertEqual(qwen["10"]["inputs"]["cfg"], 1.0)

    def test_the_comfyui_img2img_graphs_encode_the_input_and_denoise(self):
        from scripts.launchers.speech.asr.shared import comfyui_generation

        request = {"prompt": "a cube", "width": 512, "_init_image_name": "init.png", "strength": 0.6}
        nova = comfyui_generation.image_graph(request)
        self.assertEqual(nova["20"]["class_type"], "LoadImage")
        self.assertEqual(nova["22"]["class_type"], "VAEEncode")
        self.assertEqual(nova["10"]["inputs"]["latent_image"], ["22", 0])
        self.assertEqual(nova["10"]["inputs"]["denoise"], 0.6)
        qwen = comfyui_generation._qwen21_image_graph(request)
        self.assertEqual(qwen["10"]["inputs"]["latent_image"], ["22", 0])
        self.assertEqual(qwen["10"]["inputs"]["denoise"], 0.6)
        flux3 = comfyui_generation._flux3_image_graph(request)
        self.assertEqual(flux3["23"]["class_type"], "SplitSigmasDenoise")
        self.assertEqual(flux3["24"]["class_type"], "AddNoise")
        self.assertEqual(flux3["10"]["inputs"]["sigmas"], ["23", 1])
        self.assertEqual(flux3["10"]["inputs"]["latent_image"], ["24", 0])
        raw, mime = comfyui_generation._decode_init_image("data:image/png;base64,aGVsbG8=")
        self.assertEqual((raw, mime), (b"hello", "image/png"))

    def test_the_video_service_joins_the_lifecycle_only_when_supplied(self):
        runtime = _practice_runtime()
        plain = runtime.build(audio_service=_audio_service)
        self.assertNotIn("videogen", plain.groups)
        runtime.start_comfyui = lambda: None
        with_comfyui = runtime.build(audio_service=_audio_service)
        self.assertEqual(with_comfyui.groups["videogen"], "comfyui")
        self.assertIsNotNone(runtime.video_url())
        runtime.start_comfyui = None
        self.assertIsNone(runtime.video_url())

    def test_supplied_image_service_joins_the_lifecycle_unloaded(self):
        runtime = _practice_runtime()
        runtime.start_image = lambda: None
        lifecycle = runtime.build(audio_service=_audio_service)
        self.assertIn("image", lifecycle.groups)
        self.assertEqual(lifecycle.states["image"], "unloaded")
        self.assertEqual(runtime.stage_for("POST", "/v1/images/generations"), "image")
        self.assertIsNotNone(runtime.image_url())

    def test_stage_modes_cover_preload_load_on_first_per_request_evictable_and_unloaded(self):
        from scripts.launchers.speech.asr.shared import stages as speech_stages

        process = running_process(pid=321)
        stops: list[object] = []
        manager = ServiceLifecycle({"chat": Service(lambda: process)}, {"llm": "chat"}, stop=stops.append)
        self.assertEqual(manager.modes["llm"], "load-on-first")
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
        speech_stages.change(runtime, {"stage": "llm", "mode": "load-on-first"}, sessions)
        self.assertEqual(manager.modes["llm"], "load-on-first")
        self.assertEqual(manager.states["llm"], "unloaded")
        with manager.use("llm"):
            pass
        self.assertEqual(manager.modes["llm"], "load-on-first")
        self.assertEqual(manager.states["llm"], "loaded")
        speech_stages.change(runtime, {"stage": "llm", "mode": "per-request"}, sessions)
        self.assertEqual(manager.modes["llm"], "per-request")
        self.assertEqual(manager.states["llm"], "unloaded")
        with manager.use("llm"):
            pass
        self.assertEqual(manager.modes["llm"], "per-request")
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
        manager = ServiceLifecycle({"audiocpp": Service(lambda: process)}, {"asr": "audiocpp"}, stop=stops.append)
        manager.modes["asr"] = "per-request"
        try:
            with manager.use("asr", "session_open"):
                pass
            self.assertEqual(manager.states["asr"], "loaded")
            with manager.use("asr"):
                pass
            self.assertEqual(manager.states["asr"], "unloaded")
        finally:
            manager.close()

    def test_videogen_stage_defaults_to_load_on_first(self):
        manager = ServiceLifecycle({"videogen": Service(lambda: None)}, {"videogen": "videogen"})
        try:
            self.assertEqual(manager.modes["videogen"], "load-on-first")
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
        from scripts.launchers.speech.asr.shared.lifecycle_http import _change

        runtime, sessions = _RuntimeStub(), _SessionsStub()
        _change("/workspace/lifecycle", {"stage": "tts", "mode": "unloaded"}, runtime, sessions)
        self.assertEqual(sessions.resets, [])
        self.assertEqual(runtime.lifecycle.releases, ["tts"])

    def test_combination_applies_modes_and_preloads_only_labeled_stages(self):
        from scripts.launchers.speech.asr.shared import stages as speech_stages

        self.assertTrue(all("preload" not in name for name in speech_stages.COMBINATIONS))
        runtime, sessions = _RuntimeStub(), _SessionsStub()
        speech_stages.apply_combination(runtime, "llm-tts-evictable-image", sessions)
        self.assertEqual(
            runtime.lifecycle.modes,
            {
                "asr": "unloaded",
                "tts": "load-on-first",
                "llm": "load-on-first",
                "image": "evictable",
                "videogen": "unloaded",
            },
        )
        self.assertEqual(runtime.lifecycle.releases, ["asr", "llm", "image", "tts", "videogen"])
        self.assertEqual(runtime.loads, [])
        self.assertEqual(sessions.resets, [runtime.controls.engine])
        self.assertEqual(
            speech_stages.combination_picks("language-llm-tts-asr"),
            {
                "asr": profile_cfg.DEFAULT_ASR.value,
                "tts": profile_cfg.DEFAULT_MULTILINGUAL_TTS,
                "llm": profile_cfg.DEFAULT_MULTILINGUAL_LLM,
            },
        )
        self.assertEqual(
            speech_stages.combination_picks("llm-tts-asr"),
            {"asr": profile_cfg.DEFAULT_ASR.value, "tts": profile_cfg.DEFAULT_TTS, "llm": profile_cfg.DEFAULT_LLM},
        )
        preload_runtime, preload_sessions = _RuntimeStub(), _SessionsStub()
        speech_stages.apply_combination(preload_runtime, "llm-tts-preload-image", preload_sessions)
        self.assertEqual(preload_runtime.lifecycle.modes["image"], "preload")
        self.assertEqual(preload_runtime.lifecycle.releases, ["asr", "llm", "tts", "videogen"])
        self.assertEqual(preload_runtime.loads, ["image"])
        with self.assertRaisesRegex(ValueError, "Unknown combination"):
            speech_stages.apply_combination(runtime, "llm-tts-bogus", sessions)

    def test_videogen_stage_loads_through_the_same_change_route(self):
        from scripts.launchers.speech.asr.shared.lifecycle_http import _change

        runtime, sessions = _RuntimeStub(), _SessionsStub()
        _change("/workspace/lifecycle", {"stage": "videogen", "mode": "preload"}, runtime, sessions)
        self.assertEqual(runtime.loads, ["videogen"])

    def test_practice_and_tests_have_one_html_without_duplicate_controls(self):
        from html.parser import HTMLParser

        from scripts.launchers.speech.both.audiocpp import tts_proxy

        ids = []

        class Controls(HTMLParser):
            def handle_starttag(self, tag, attrs):
                ids.extend(value for name, value in attrs if name == "id")

        practice = tts_proxy.test_asset("/language-practice")
        tests = tts_proxy.test_asset("/fullstacktest/")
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
        self.assertIn('class="chat-layout io-columns"', html)
        self.assertIn('<link rel="stylesheet" href="/shared/io.css">', html)
        self.assertIn('<link rel="stylesheet" href="/speech.css">', html)
        self.assertLess(html.index('<form id="form">'), html.index('id="conversation-history"'))
        stylesheet = tts_proxy.test_asset("/speech.css")
        self.assertIsNotNone(stylesheet)
        assert stylesheet is not None
        css = stylesheet[0].decode("utf-8")
        shared = tts_proxy.test_asset("/shared/io.css")
        self.assertIsNotNone(shared)
        assert shared is not None
        self.assertIn("grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);", shared[0].decode("utf-8"))
        composer = html.split('<form id="form">', 1)[1].split("</form>", 1)[0]
        conversation = html.split('<section id="conversation-history"', 1)[1].split("</section>", 1)[0]
        self.assertIn('id="record"', composer)
        self.assertNotIn('id="upload-turns"', composer)
        self.assertNotIn('id="image-generate"', composer)
        self.assertNotIn('id="image-generate-send"', composer)
        self.assertIn('id="upload-turns"', conversation)
        self.assertIn("Replay as live turns</label>", conversation)
        self.assertNotIn("Replay WAV</label>", html)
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
            "html:not([data-view=practice]) :is(#language-settings,.language-pickers,.multilingual-pickers)",
            "html[data-view=settings] #media-test",
            "html[data-view=test] #media-test { display:none!important; }",
            "html[data-view=settings] #media-test .media-action",
            "html[data-view=settings] #image-choice { order:4; }",
            "html[data-view=settings] #video-choice { order:5; }",
        ):
            self.assertIn(rule, css)
        self.assertIn('<section id="language-settings">', html)
        self.assertNotIn('<details id="language-settings">', html)
        self.assertNotIn("Adds language and correction guidance.", html)
        header = html.split('<header class="page-head">', 1)[1].split("</header>", 1)[0]
        self.assertIn('id="workspace-title"', header)
        self.assertNotIn('class="language-pickers"', header)
        self.assertNotIn('id="enable-tts"', header)
        options = html.split('<div class="page-options">', 1)[1].split('<div id="workspace-options">', 1)[0]
        self.assertIn('class="language-pickers"', options)
        for name in ("assistant-practice-toggle", "language", "learning-level", "correction-mode"):
            self.assertIn(f'id="{name}"', options)
        for name in ("enable-tts", "enable-llm", "enable-image", "speaker-picker", "speaker"):
            self.assertIn(f'id="{name}"', options)
        self.assertIn('id="enable-image" aria-pressed="true" aria-label="Image source: LLM response"', options)
        self.assertIn(">Image: LLM</button>", options)
        self.assertNotIn('id="enable-asr"', options)
        self.assertIn('id="enable-asr" aria-pressed="true" hidden', html)
        self.assertGreater(html.index('id="language-settings"'), html.index('<div id="workspace-options">'))
        self.assertGreater(html.index('id="measurements"'), html.index('<div id="workspace-options">'))
        self.assertGreater(html.index('id="comparison"'), html.index('<div id="workspace-options">'))
        self.assertIn("video-choice", ids)
        self.assertIn("video-prompt", ids)
        self.assertIn("media-test", ids)
        self.assertNotIn("image-prompt", ids)
        self.assertNotIn("image-result-figure", ids)
        self.assertNotIn("run-all-stages", html)
        self.assertNotIn("Run all enabled stages", html)
        self.assertGreater(html.index('id="image-choice"'), html.index('<div id="workspace-options">'))
        self.assertGreater(html.index('id="video-choice"'), html.index('<div id="workspace-options">'))
        image_backend = html.split('id="image-backend"', 1)[1].split("</select>", 1)[0]
        self.assertNotIn("comfyui-video", image_backend)

    def test_silence_before_send_is_a_bounded_session_option(self):
        from scripts.launchers.speech.asr.shared.streaming import live

        self.assertEqual(live._vad_settings(900).silence_ms, 900)
        self.assertEqual(live._vad_settings().silence_ms, speech_cfg.AUDIOCPP_VAD.silence_ms)
        with self.assertRaises(ValueError):
            live._vad_settings(100)

    def test_shared_test_page_uses_actual_practice_tts_without_advertising_streaming(self):
        from scripts.launchers.speech.asr.shared import http_api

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
        self.assertEqual(result["practice_url"], "/language-practice")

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
        from scripts.launchers.shared.transport.multipart import audio_upload
        from scripts.launchers.speech.asr.shared.resident_backend import ResidentBackend

        body, kind = audio_upload(b"wave", {"language": "en"})
        calls: list[tuple[object, ...]] = []

        def post(*args: object) -> tuple[bytes, str]:
            calls.append(args)
            return b'{"text":"hello"}', "application/json"

        ResidentBackend(speech_cfg.COHERE_ASR).transcribe(body, kind, post=post)
        payload = cast(bytes, calls[0][1])
        self.assertIn(b"benchmark-asr", payload)

    def test_parakeet_profiles_omit_the_language_field(self):
        from scripts.launchers.shared.transport.multipart import audio_upload
        from scripts.launchers.speech.asr.shared.resident_backend import ResidentBackend

        body, kind = audio_upload(b"wave", {"language": "fr", "response_format": "json"})
        calls: list[tuple[object, ...]] = []

        def post(*args: object) -> tuple[bytes, str]:
            calls.append(args)
            return b'{"text":"bonjour"}', "application/json"

        for settings in (speech_cfg.PARAKEETCPP_V3_ASR, speech_cfg.PARAKEETCPP_FLUID_ASR):
            calls.clear()
            with self.subTest(profile=settings.profile):
                ResidentBackend(settings).transcribe(body, kind, post=post)
                self.assertNotIn(b'name="language"', cast(bytes, calls[0][1]))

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
            profile_cfg.AsrStartupEngine.PARAKEET_FLUID,
        ):
            self.assertTrue(live.supported(engine))
            self.assertTrue(selector.model(engine).suffix in (".gguf", ".bin"))
        self.assertFalse(live.supported(profile_cfg.AsrStartupEngine.QWEN3_ASR))
