"""Practice routing/lifecycle contracts without models, microphones or GPU access."""

import io
import json
import queue
import subprocess
import threading
import unittest
from email.message import Message
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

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
from scripts.launchers.runtime import gpu_selection
from scripts.tests.shared.model_free import fixture_processes
from scripts.tests.shared.process_fixtures import running_process


class PracticeTests(unittest.TestCase):
    def setUp(self) -> None:
        """Model-free command building uses a fixed device id instead of a native probe."""
        patcher = patch.object(gpu_selection, "discrete_device_id", return_value="Vulkan0")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_chat_model_commands_use_allowlisted_model_and_refuse_browser_paths(self):
        from scripts.config.models import api as models
        from scripts.launchers.llamacpp import chat_models, language_practice

        allowed = {entry["id"] for entry in chat_models.catalog()}
        candidate = next(
            row
            for row in models.MODELS
            if row.label in allowed and row.path != speech_cfg.GEMMA_AUDIO_ASR.model and "mmproj" not in row.path.name
        )
        command = language_practice.chat_command(candidate.label)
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
        runtime.start_image = Mock()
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
        runtime.controls, runtime.start_chat, runtime.no_tts = controls, Mock(), False
        runtime.start_image = None
        with patch.object(PracticeRuntime, "audio_service", return_value=Mock()):
            plain = runtime.build()
        self.assertNotIn("image", plain.groups)
        runtime.start_image = Mock()
        with patch.object(PracticeRuntime, "audio_service", return_value=Mock()):
            with_image = runtime.build()
        self.assertEqual(with_image.groups["image"], "image")
        self.assertEqual(with_image.models["image"], base_cfg.SDCPP_SERVICE.model)
        with_image.close()

    def test_the_image_relay_strips_the_browser_origin_before_forwarding(self):
        handler = server._AsrProxyHandler.__new__(server._AsrProxyHandler)
        handler.headers = Message()
        handler.headers["Origin"] = "http://127.0.0.1:5003"
        handler.headers["Content-Type"] = "application/json"
        handler.path = "/v1/images/generations"
        with (
            patch.object(server, "read_request_body", return_value=b"{}"),
            patch.object(server, "relay_stream") as relay,
        ):
            handler._relay(
                "POST",
                "/v1/images/generations",
                profile_cfg.AsrStartupEngine.AUDIOCPP,
                None,
                None,
                "http://127.0.0.1:1234",
            )
        forwarded = relay.call_args.args
        self.assertEqual(forwarded[2], "http://127.0.0.1:1234/v1/images/generations")
        self.assertFalse(any(key.lower() == "origin" for key in forwarded[3]))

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

    def test_a_dead_comfyui_fails_the_poll_loudly(self):
        from scripts.launchers.asr.shared import comfyui_generation

        refused = comfyui_generation.requests.ConnectionError("refused")
        with (
            patch.object(comfyui_generation.requests, "get", side_effect=refused),
            self.assertRaisesRegex(RuntimeError, "stopped answering while polling"),
        ):
            comfyui_generation.wait("http://127.0.0.1:18188", "prompt-1")

    def test_a_video_output_is_read_from_the_images_key(self):
        from scripts.launchers.asr.shared import comfyui_generation

        entry = {"outputs": {"23": {"images": [{"filename": "clip.mp4", "subfolder": "", "type": "output"}]}}}
        self.assertEqual(comfyui_generation.output_file(entry, "videos")["filename"], "clip.mp4")

    def test_a_comfyui_image_is_saved_as_webp(self):
        from scripts.launchers.asr.shared import comfyui_generation
        from scripts.shared.image_formats import webp_bytes
        from scripts.tests.shared.media_fixtures import PLACEHOLDER_PNG

        with TemporaryDirectory() as folder:
            with (
                patch.object(comfyui_generation, "submit", return_value="prompt-1"),
                patch.object(comfyui_generation, "wait", return_value={}),
                patch.object(comfyui_generation, "output_file", return_value={"filename": "image.png"}),
                patch.object(comfyui_generation, "fetch", return_value=PLACEHOLDER_PNG),
            ):
                result = comfyui_generation.generate(
                    "http://127.0.0.1:8188", {"backend": "comfyui-image", "prompt": "cube"}, Path(folder)
                )
            saved = list((Path(folder) / "image" / "comfyui").glob("*.webp"))
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0].read_bytes(), webp_bytes(PLACEHOLDER_PNG))
            self.assertEqual(result["image"]["filename"], saved[0].name)
            self.assertEqual(result["image"]["mime"], "image/webp")

    def test_the_video_service_joins_the_lifecycle_only_when_supplied(self):
        from scripts.launchers.asr.shared.practice_runtime import PracticeRuntime
        from scripts.launchers.asr.shared.practice_selection import Selection

        controls = Selection(profile_cfg.AsrStartupEngine.GEMMA_AUDIO, "tts")
        runtime = PracticeRuntime.__new__(PracticeRuntime)
        runtime.controls, runtime.start_chat, runtime.no_tts = controls, Mock(), False
        runtime.start_image = None
        runtime.start_comfyui = None
        with patch.object(PracticeRuntime, "audio_service", return_value=Mock()):
            plain = runtime.build()
        self.assertNotIn("video", plain.groups)
        runtime.start_comfyui = Mock()
        with patch.object(PracticeRuntime, "audio_service", return_value=Mock()):
            with_comfyui = runtime.build()
        self.assertEqual(with_comfyui.groups["video"], "video")
        self.assertIsNotNone(runtime.video_url())
        runtime.start_comfyui = None
        self.assertIsNone(runtime.video_url())

    def test_supplied_image_service_joins_the_lifecycle_unloaded(self):
        from scripts.launchers.asr.shared.practice_runtime import PracticeRuntime
        from scripts.launchers.asr.shared.practice_selection import Selection

        controls = Selection(profile_cfg.AsrStartupEngine.GEMMA_AUDIO, "tts")
        runtime = PracticeRuntime.__new__(PracticeRuntime)
        runtime.controls, runtime.start_chat, runtime.no_tts = controls, Mock(), False
        runtime.start_image = Mock()
        with patch.object(PracticeRuntime, "audio_service", return_value=Mock()):
            lifecycle = runtime.build()
        self.assertIn("image", lifecycle.groups)
        self.assertEqual(lifecycle.states["image"], "unloaded")
        self.assertEqual(runtime.stage_for("POST", "/v1/images/generations"), "image")
        self.assertIsNotNone(runtime.image_url())

    def test_stage_modes_cover_loaded_on_demand_load_unload_and_unloaded(self):
        from scripts.launchers.asr.shared import stages as speech_stages
        from scripts.launchers.shared.services import service_lifecycle as owner
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        process = running_process(pid=321)
        manager = ServiceLifecycle({"chat": Service(Mock(return_value=process))}, {"llm": "chat"})
        runtime = SimpleNamespace(
            lifecycle=manager,
            controls=SimpleNamespace(engine="engine"),
            load=lambda stage: manager.ensure(stage),
            snapshot=manager.snapshot,
        )
        sessions = Mock()
        with patch.object(owner, "stop_owned"):
            speech_stages.change(runtime, {"stage": "llm", "mode": "unloaded"}, sessions)
            self.assertEqual(manager.modes["llm"], "unloaded")
            with self.assertRaisesRegex(RuntimeError, "LLM is unloaded"):
                manager.ensure("llm")
            speech_stages.change(runtime, {"stage": "llm", "mode": "loaded"}, sessions)
            self.assertEqual(manager.modes["llm"], "loaded")
            self.assertEqual(manager.states["llm"], "loaded")
            speech_stages.change(runtime, {"stage": "llm", "mode": "on_demand_load"}, sessions)
            self.assertEqual(manager.modes["llm"], "on_demand_load")
            self.assertEqual(manager.states["llm"], "unloaded")
            with manager.use("llm"):
                pass
            self.assertEqual(manager.modes["llm"], "on_demand_load")
            self.assertEqual(manager.states["llm"], "loaded")
            speech_stages.change(runtime, {"stage": "llm", "mode": "on_demand_load_unload"}, sessions)
            self.assertEqual(manager.modes["llm"], "on_demand_load_unload")
            self.assertEqual(manager.states["llm"], "unloaded")
            with manager.use("llm"):
                pass
            self.assertEqual(manager.modes["llm"], "on_demand_load_unload")
            self.assertEqual(manager.states["llm"], "unloaded")
            self.assertEqual(manager.active_stages["llm"], 0)
            speech_stages.change(runtime, {"stage": "llm", "mode": "on_demand_load_evict"}, sessions)
            self.assertEqual(manager.modes["llm"], "on_demand_load_evict")
            self.assertEqual(manager.states["llm"], "unloaded")
            with manager.use("llm"):
                pass
            self.assertEqual(manager.modes["llm"], "on_demand_load_evict")
            self.assertEqual(manager.states["llm"], "loaded")
            manager.close()

    def test_evict_mode_pre_evicts_only_the_lowest_priority_stage_needed_for_known_vram(self):
        from scripts.launchers.shared.services import service_lifecycle as owner
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        usage = {"used": 10000.0, "total": 16000.0}
        processes = {stage: running_process(pid=pid) for stage, pid in {"tts": 401, "asr": 402, "llm": 403}.items()}

        def start(stage):
            def launch():
                usage["used"] += {"tts": 0.0, "asr": 1000.0, "llm": 6000.0}[stage]
                return processes[stage]

            return launch

        def stop(process):
            usage["used"] -= {"401": 0.0, "402": 1000.0, "403": 6000.0}[str(process.pid)]

        services = {stage: Service(start(stage)) for stage in ("tts", "asr", "llm")}
        measured = Mock()
        manager = ServiceLifecycle(
            services,
            {stage: stage for stage in services},
            models={"llm": "model.gguf"},
            vram=lambda: (usage["used"], usage["total"]),
            estimates={"llm": 6000.0},
            on_measured=measured,
        )
        with patch.object(owner, "stop_owned", side_effect=stop):
            manager.ensure("tts")
            manager.ensure("asr")
            manager.modes["tts"] = manager.modes["asr"] = "on_demand_load_evict"
            manager.modes["llm"] = "on_demand_load_evict"
            manager.ensure("llm")
            self.assertIn("tts", services["tts"].residents)
            self.assertNotIn("asr", services["asr"].residents)
            self.assertIn("llm", services["llm"].residents)
            self.assertEqual([row for row in manager.events if row.get("reason") == "evicted"][0]["stage"], "asr")
            snapshot = manager.snapshot()["stages"]
            self.assertEqual(snapshot["llm"]["required_mb"], 6000.0)
            self.assertEqual(snapshot["llm"]["requirement_source"], "measured")
            measured.assert_any_call("llm", 6000.0)
            manager.close()

    def test_evict_mode_retries_after_failure_skipping_active_and_non_evictable_stages(self):
        from scripts.launchers.shared.services import service_lifecycle as owner
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        processes = {
            stage: running_process(pid=pid) for stage, pid in {"tts": 501, "asr": 502, "image": 503, "llm": 504}.items()
        }
        llm_start = Mock(side_effect=[RuntimeError("out of memory"), processes["llm"]])
        services = {
            "tts": Service(Mock(return_value=processes["tts"])),
            "asr": Service(Mock(return_value=processes["asr"])),
            "image": Service(Mock(return_value=processes["image"])),
            "llm": Service(llm_start),
        }
        manager = ServiceLifecycle(services, {stage: stage for stage in services})
        with patch.object(owner, "stop_owned") as stop:
            for stage in services:
                manager.modes[stage] = "on_demand_load_evict"
            manager.ensure("tts")
            manager.ensure("asr")
            manager.ensure("image")
            with manager.use("image"):
                manager.ensure("llm")
            self.assertEqual(llm_start.call_count, 2)
            stop.assert_called_once_with(processes["asr"])
            self.assertIn("tts", services["tts"].residents)
            self.assertNotIn("asr", services["asr"].residents)
            self.assertIn("image", services["image"].residents)
            self.assertIn("llm", services["llm"].residents)
            self.assertEqual(manager.events[-1]["phase"], "request")
            manager.close()

    def test_evict_mode_does_not_evict_non_evictable_residents(self):
        from scripts.launchers.shared.services import service_lifecycle as owner
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        tts_process = running_process(pid=601)
        tts = Service(Mock(return_value=tts_process))
        llm = Service(Mock(side_effect=RuntimeError("out of memory")))
        manager = ServiceLifecycle({"tts": tts, "llm": llm}, {"tts": "tts", "llm": "llm"})
        with patch.object(owner, "stop_owned"):
            manager.ensure("tts")
            with self.assertRaisesRegex(RuntimeError, "out of memory"):
                manager.ensure("llm")
            self.assertIn("tts", tts.residents)
            self.assertEqual(manager.states["llm"], "failed")
            manager.close()

    def test_stage_priority_is_validated_and_stored(self):
        from scripts.launchers.asr.shared import stages as speech_stages
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        manager = ServiceLifecycle({"chat": Service(Mock())}, {"llm": "chat"})
        runtime = SimpleNamespace(lifecycle=manager, snapshot=manager.snapshot)
        snapshot = speech_stages.change_priority(runtime, {"stage": "llm", "priority": 2})
        self.assertEqual(snapshot["stages"]["llm"]["priority"], 2)
        self.assertEqual(manager.priorities["llm"], 2)
        for value in (0, 6, True, "2"):
            with self.assertRaisesRegex(ValueError, "Priority"):
                speech_stages.change_priority(runtime, {"stage": "llm", "priority": value})
        with self.assertRaisesRegex(ValueError, "stage"):
            speech_stages.change_priority(runtime, {"stage": "image", "priority": 2})
        manager.close()

    def test_on_demand_load_unload_defers_a_session_until_its_next_request(self):
        from scripts.launchers.shared.services import service_lifecycle as owner
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        process = running_process(pid=321)
        manager = ServiceLifecycle({"audio": Service(Mock(return_value=process))}, {"asr": "audio"})
        manager.modes["asr"] = "on_demand_load_unload"
        try:
            with patch.object(owner, "stop_owned"):
                with manager.use("asr", "session_open"):
                    pass
                self.assertEqual(manager.states["asr"], "loaded")
                with manager.use("asr"):
                    pass
                self.assertEqual(manager.states["asr"], "unloaded")
        finally:
            manager.close()

    def test_video_stage_defaults_to_unloaded(self):
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        manager = ServiceLifecycle({"video": Service(Mock())}, {"video": "video"})
        try:
            self.assertEqual(manager.modes["video"], "unloaded")
            with self.assertRaisesRegex(RuntimeError, "VIDEO is unloaded"):
                manager.ensure("video")
        finally:
            manager.close()

    def test_http_entry_runs_lifecycle_before_forwarding_a_cold_request(self):
        from scripts.launchers.shared.services import service_lifecycle as owner
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        process = running_process(pid=123)
        start = Mock(return_value=process)
        manager = ServiceLifecycle({"chat": Service(start)}, {"llm": "chat"})
        runtime = SimpleNamespace(lifecycle=manager, stage_for=lambda method, path: "llm")

        def serve(handler, *_args):
            instance = handler.__new__(handler)
            instance.path = "/v1/chat/completions"
            instance.headers = Message()
            instance._route_request = Mock()
            instance.do_POST()
            start.assert_called_once()
            instance._route_request.assert_called_once_with("POST")

        with (
            patch.object(server, "serve_proxy", side_effect=serve),
            patch.object(live, "Sessions"),
            patch.object(owner, "stop_owned"),
        ):
            server.run_proxy(profile_cfg.AsrStartupEngine.AUDIOCPP, "127.0.0.1", 9999, runtime=runtime)
            manager.close()
        self.assertEqual([row["phase"] for row in manager.events], ["startup_ready", "request"])

    def test_on_demand_services_split_timings_and_keep_other_shared_models(self):
        from scripts.launchers.shared.services import service_lifecycle as owner
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        clock = [0.0]
        process = running_process(pid=123)

        def start():
            clock[0] += 10
            return process

        def load(_stage):
            clock[0] += 20

        start_mock, load_mock, unload_mock = Mock(side_effect=start), Mock(side_effect=load), Mock()
        service = Service(start_mock, load_mock, unload_mock)
        manager = ServiceLifecycle(
            {"audio": service},
            {"asr": "audio", "tts": "audio"},
            models={"asr": "asr-q8.gguf", "tts": "supertonic-q8.gguf"},
        )
        start_mock.assert_not_called()
        with (
            patch.object(owner.time, "perf_counter", side_effect=lambda: clock[0]),
            patch.object(owner, "stop_owned") as stop,
        ):
            with manager.use("asr"):
                clock[0] += 3
            manager.ensure("tts")
            manager.release("asr")
            stop.assert_not_called()
            self.assertEqual(manager.states["tts"], "loaded")
            unload_mock.assert_called_once_with("asr")
            manager.release("tts")
            stop.assert_called_once_with(process)
        start_mock.assert_called_once()
        phases = {row["phase"]: row for row in manager.events[:3]}
        self.assertEqual(phases["startup_ready"]["duration_ms"], 10000)
        self.assertEqual(phases["model_load"]["duration_ms"], 20000)
        self.assertEqual(phases["request"]["duration_ms"], 3000)
        self.assertTrue(phases["request"]["excludes_startup"])
        manager.models["asr"] = "different.gguf"
        self.assertEqual(phases["request"]["model"], "asr-q8.gguf")
        self.assertEqual(phases["model_load"]["model"], "asr-q8.gguf")

    def test_reused_services_cannot_be_unloaded_by_workspace(self):
        from scripts.launchers.shared.services import service_lifecycle as owner
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        service = Service(lambda: None)
        manager = ServiceLifecycle({"chat": service}, {"llm": "chat"})
        manager.ensure("llm")
        with patch.object(owner, "stop_owned") as stop:
            with self.assertRaisesRegex(RuntimeError, "not owned"):
                manager.release("llm")
            manager.close()
        stop.assert_not_called()
        self.assertEqual(manager.states["llm"], "external")

    def test_active_requests_block_unload_and_failures_remain_visible(self):
        from scripts.launchers.shared.services import service_lifecycle as owner
        from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

        process = running_process(pid=1)
        manager = ServiceLifecycle({"chat": Service(lambda: process)}, {"llm": "chat"})
        with patch.object(owner, "stop_owned"):
            with manager.use("llm"), self.assertRaisesRegex(RuntimeError, "active"):
                manager.release("llm")
            manager.close()
        broken = Service(lambda: process, Mock(side_effect=RuntimeError("synthetic model load failure")))
        failed = ServiceLifecycle({"audio": broken}, {"tts": "audio"})
        with self.assertRaisesRegex(RuntimeError, "synthetic"):
            failed.ensure("tts")
        self.assertEqual(failed.states["tts"], "failed")
        self.assertEqual(failed.events[-1]["phase"], "load_failed")
        with patch.object(owner, "stop_owned") as stop:
            failed.release("tts")
            stop.assert_called_once_with(process)

    def test_unloading_tts_does_not_cancel_asr_capture(self):
        from scripts.launchers.asr.shared.lifecycle_http import _change

        runtime, sessions = Mock(), Mock()
        _change("/workspace/lifecycle", {"stage": "tts", "mode": "unloaded"}, runtime, sessions)
        sessions.reset.assert_not_called()
        runtime.lifecycle.release.assert_called_once_with("tts")

    def test_combination_makes_exactly_its_stages_resident(self):
        from scripts.launchers.asr.shared import stages as speech_stages

        runtime, sessions = Mock(), Mock()
        speech_stages.apply_combination(runtime, "llm_image", sessions)
        self.assertEqual([call.args[0] for call in runtime.lifecycle.release.call_args_list], ["asr", "tts", "video"])
        self.assertEqual([call.args[0] for call in runtime.load.call_args_list], ["llm", "image"])
        sessions.reset.assert_called_once_with(runtime.controls.engine)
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
        self.assertEqual(
            speech_stages.combination_picks("llm_image"),
            {"asr": profile_cfg.DEFAULT_ASR.value, "tts": profile_cfg.DEFAULT_TTS, "llm": profile_cfg.DEFAULT_LLM},
        )
        self.assertEqual(
            speech_stages.combination_picks("video"),
            {"asr": profile_cfg.DEFAULT_ASR.value, "tts": profile_cfg.DEFAULT_TTS, "llm": profile_cfg.DEFAULT_LLM},
        )
        demand_runtime, demand_sessions = Mock(), Mock()
        speech_stages.apply_combination(demand_runtime, "llm_tts_on_demand_image", demand_sessions)
        self.assertEqual(
            [call.args[0] for call in demand_runtime.lifecycle.release.call_args_list], ["asr", "image", "video"]
        )
        self.assertEqual([call.args[0] for call in demand_runtime.load.call_args_list], ["tts", "llm"])
        with self.assertRaisesRegex(ValueError, "Unknown combination"):
            speech_stages.apply_combination(runtime, "llm_tts_bogus", sessions)

    def test_video_stage_loads_through_the_same_change_route(self):
        from scripts.launchers.asr.shared.lifecycle_http import _change

        runtime, sessions = Mock(), Mock()
        _change("/workspace/lifecycle", {"stage": "video", "mode": "loaded"}, runtime, sessions)
        runtime.load.assert_called_once_with("video")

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
        self.assertLess(html.index('<form id="form">'), html.index('id="conversation-history"'))
        self.assertIn(".chat-layout { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr)", html)
        composer = html.split('<form id="form">', 1)[1].split("</form>", 1)[0]
        conversation = html.split('<section id="conversation-history"', 1)[1].split("</section>", 1)[0]
        self.assertIn('id="record"', composer)
        self.assertIn('id="upload-turns"', composer)
        self.assertIn('id="image-generate"', composer)
        self.assertIn('id="image-generate-send"', composer)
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
        for name in ("enable-asr", "enable-llm", "enable-tts", "measurements"):
            self.assertIn(name, ids)
        self.assertIn("html[data-view=settings] .chat", html)
        self.assertIn("html[data-view=settings] :is(#enable-asr,#enable-tts,#enable-llm)", html)
        self.assertIn("html[data-view=comparison] .chat", html)
        self.assertIn("html:not([data-view=practice]) :is(#language-settings,.language-pickers)", html)
        self.assertIn('<details id="language-settings">', html)
        self.assertNotIn("Adds language and correction guidance.", html)
        header = html.split('<header class="page-head">', 1)[1].split("</header>", 1)[0]
        self.assertIn('class="language-pickers"', header)
        for name in ("assistant-practice-toggle", "language", "learning-level", "correction-mode"):
            self.assertIn(f'id="{name}"', header)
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
        self.assertIn("html[data-view=settings] #media-test", html)
        self.assertIn("html[data-view=test] #media-test { display:none!important; }", html)
        self.assertIn("html[data-view=settings] #media-test .media-action", html)
        self.assertIn("html[data-view=settings] #image-choice { order:4; }", html)
        self.assertIn("html[data-view=settings] #video-choice { order:5; }", html)
        image_backend = html.split('id="image-backend"', 1)[1].split("</select>", 1)[0]
        self.assertNotIn("comfyui-video", image_backend)

    def test_silence_before_send_is_a_bounded_session_option(self):
        from scripts.launchers.asr.shared.streaming import live

        self.assertEqual(live.vad_settings(900).silence_ms, 900)
        self.assertEqual(live.vad_settings().silence_ms, speech_cfg.AUDIOCPP_VAD.silence_ms)
        with self.assertRaises(ValueError):
            live.vad_settings(100)

    def test_shared_test_page_uses_actual_practice_tts_without_advertising_streaming(self):
        from scripts.launchers.asr.shared import http_api

        spec = {"id": profile_cfg.LANGUAGE_PRACTICE.tts_model, "family": "supertonic", "path": "selected.gguf"}
        with (
            patch.object(http_api.practice_models, "tts_spec", return_value=spec),
            patch.object(http_api.audiocpp_catalog, "runtime_defaults", return_value={}) as defaults,
        ):
            result = http_api._workspace_defaults()
        self.assertEqual(defaults.call_args.kwargs["specs"], [spec])
        self.assertEqual(defaults.call_args.args[0].model, profile_cfg.LANGUAGE_PRACTICE.tts_model)
        self.assertFalse(result["streaming_supported"])
        self.assertTrue(result["practice_gateway"])
        self.assertEqual(result["practice_url"], "/practice")

    def test_launcher_starts_only_gateway_without_eager_models(self):
        from scripts.launchers.asr.shared import workspace as practice
        from scripts.launchers.workbench import actions

        runtime = Mock()
        runtime.chat_url.return_value = "http://chat.invalid"
        runtime.speech_url.return_value = "http://speech.invalid"
        with (
            patch.object(practice, "saved_controls", return_value=SimpleNamespace(engine="engine")) as controls,
            patch.object(actions, "PracticeRuntime", return_value=runtime) as build,
            patch.object(actions, "make_handler", return_value=(type("Handler", (), {}), Mock())) as make,
            patch.object(actions.language_practice, "start_chat") as chat,
        ):
            try:
                actions._ensure_practice()
                chat.assert_not_called()
                build.assert_called_once()
                make.assert_called_once()
                controls.assert_called_once_with()
                self.assertTrue(actions.practice_hosted())
            finally:
                actions._teardown_practice()

    def test_cohere_resident_upload_sets_native_model_identifier(self):
        from scripts.launchers.asr.shared import resident_backend
        from scripts.launchers.asr.shared.resident_backend import ResidentBackend
        from scripts.launchers.shared.transport.multipart import audio_upload

        body, kind = audio_upload(b"wave", {"language": "en"})
        with patch.object(
            resident_backend.requests, "post", return_value=(b'{"text":"hello"}', "application/json")
        ) as post:
            ResidentBackend(speech_cfg.COHERE_ASR).transcribe(body, kind)
        self.assertIn(b"benchmark-asr", post.call_args.args[1])

    def test_nemotron_file_upload_uses_streaming_model_transport(self):
        stream = Mock(events=queue.Queue(), done=threading.Event())
        stream.events.put({"type": "transcript.text.done", "text": "Hello"})
        import numpy as np

        samples = np.zeros(512, dtype=np.float32)
        from scripts.launchers.shared.transport.multipart import audio_upload

        body, content_type = audio_upload(b"dummy", {"language": "en"})
        with (
            patch("scripts.launchers.audiocpp.asr.decode_audio", return_value=(samples, 16000)),
            patch("scripts.launchers.audiocpp.asr.mono_resample", return_value=samples),
            patch.object(asr, "StreamingPost", return_value=stream) as transport,
        ):
            data, kind = asr.transcribe(body, content_type)
        self.assertIn("/v1/audio/transcriptions/live?", transport.call_args.args[0])
        self.assertEqual(json.loads(data), {"text": "Hello"})
        self.assertEqual(kind, "application/json")
        stream.finish.assert_called_once()
        stream.close.assert_called_once()

    def test_segment_decoding_waits_for_vad_end_and_emits_final_text(self):
        backend = Mock()
        backend.transcribe.return_value = (b'{"text":"Bonjour"}', "application/json")
        stream = SegmentStream(backend, "fr")
        stream.start()
        stream.send(bytes(2048))
        backend.transcribe.assert_not_called()
        stream.finish()
        self.assertTrue(stream.done.wait(2))
        event = stream.events.get_nowait()
        self.assertEqual(event["type"], "transcript.text.done")
        self.assertEqual(event["text"], "Bonjour")
        request = parse(*backend.transcribe.call_args.args)
        self.assertEqual(request.language, "fr")
        self.assertTrue(request.audio.startswith(b"RIFF"))
        stream.close()

    def test_segment_failures_and_buffer_limit_are_explicit(self):
        backend = Mock()
        backend.transcribe.return_value = (b'{"text":""}', "application/json")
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
        turns = Mock()
        turns.push.return_value = [{"type": "speech_start"}]
        turns.poll.return_value = [{"type": "transcript.text.done", "text": "Bonjour"}]
        sessions = live.Sessions()
        try:
            with (
                patch(
                    "scripts.launchers.asr.shared.languages.capabilities",
                    return_value={"asr": {"ready_languages": ["en", "fr"]}},
                ),
                patch.object(live, "Turns", return_value=turns),
            ):
                token = sessions.request("/asr/live/start", b'{"language":"fr"}')["session"]
                with self.assertRaisesRegex(ValueError, "Already listening"):
                    sessions.request("/asr/live/start", b"{}")
                with self.assertRaisesRegex(ValueError, "expired"):
                    sessions.request("/asr/live/wrong/stop", b"")
                with self.assertRaisesRegex(ValueError, "complete"):
                    sessions.request(f"/asr/live/{token}/audio", b"x")
                result = sessions.request(f"/asr/live/{token}/audio", bytes(2048))
                self.assertEqual(turns.push.call_count, 2)
                self.assertEqual(result["events"][-1]["text"], "Bonjour")
                sessions.request(f"/asr/live/{token}/stop", b"")
                turns.close.assert_called_once()
        finally:
            sessions.close()
        turns.close.assert_called_once()

    def test_failed_upload_closes_helper(self):
        turns = Mock()
        turns.push.side_effect = RuntimeError("backend died")
        sessions = live.Sessions()
        try:
            with (
                patch(
                    "scripts.launchers.asr.shared.languages.capabilities",
                    return_value={"asr": {"ready_languages": ["en"]}},
                ),
                patch.object(live, "Turns", return_value=turns),
            ):
                token = sessions.request("/asr/live/start", b"{}")["session"]
                with self.assertRaisesRegex(RuntimeError, "backend died"):
                    sessions.request(f"/asr/live/{token}/audio", bytes(1024))
            self.assertIsNone(sessions.turns)
            turns.close.assert_called_once()
        finally:
            sessions.close()

    def test_origin_and_payload_limits_precede_native_start(self):
        sessions = live.Sessions()
        try:
            for origin, length, expected in (("http://other.invalid", "2", 403), (None, "32769", 400)):
                headers = Message()
                headers["Host"] = "localhost:9999"
                headers["Content-Length"] = length
                if origin:
                    headers["Origin"] = origin
                handler = SimpleNamespace(headers=headers, rfile=io.BytesIO(b"{}"))
                with patch.object(live, "send_json_error") as error, patch.object(live, "Turns") as create:
                    sessions.route(handler, "POST", "/asr/live/start", profile_cfg.AsrStartupEngine.AUDIOCPP)
                    self.assertEqual(error.call_args.args[1], expected)
                    create.assert_not_called()
        finally:
            sessions.close()

    def test_both_gateways_share_live_routes_and_close_sessions(self):
        def serve(handler, *_args):
            instance = handler.__new__(handler)
            instance.path = "/asr/live/start"
            instance._forward("POST")

        for gateway in (server, kobold_lite):
            sessions = Mock()
            sessions.route.return_value = True
            with (
                patch.object(live, "Sessions", return_value=sessions),
                patch.object(gateway, "serve_proxy", side_effect=serve),
            ):
                if gateway is server:
                    server.run_proxy(profile_cfg.AsrStartupEngine.AUDIOCPP, "127.0.0.1", 9999)
                else:
                    kobold_lite.run_proxy()
            sessions.route.assert_called_once()
            sessions.close.assert_called_once()

    def test_combined_server_skips_separate_kobold_tts(self):
        with (
            patch.object(speech_cfg.KOBOLDCPP_SERVICE, "transcription_engine", profile_cfg.AsrStartupEngine.AUDIOCPP),
            patch.object(kobold, "PROXY_SERVICES", [kobold.PROXY_SERVICES[0]]),
            patch.object(kobold, "launch_module") as launch,
        ):
            processes = []
            kobold.start_proxy_services(processes, "shared")
            self.assertEqual(processes, [])
            launch.assert_not_called()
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
            with (
                self.subTest(engine=engine.value),
                patch.object(speech_cfg.KOBOLDCPP_SERVICE, "transcription_engine", engine),
                patch.object(
                    speech_cfg.KOBOLDCPP_SERVICE, "speech_engine", profile_cfg.KoboldcppSpeechStartupEngine.AUDIOCPP
                ),
                patch.object(kobold, "PROXY_SERVICES", [kobold.PROXY_SERVICES[0]]),
                patch.object(kobold, "launch_module") as launch,
            ):
                processes = []
                kobold.start_proxy_services(processes, "shared")
                self.assertEqual(processes, [])
                launch.assert_not_called()
            self.assertEqual(
                kobold_lite.speech_server(engine), f"http://127.0.0.1:{speech_cfg.AUDIOCPP_VAD.server_port}"
            )

    def test_a_recognizer_outside_audiocpp_keeps_its_own_speech_server(self):
        with patch.object(
            speech_cfg.KOBOLDCPP_SERVICE, "speech_engine", profile_cfg.KoboldcppSpeechStartupEngine.AUDIOCPP
        ):
            self.assertEqual(
                kobold_lite.speech_server(profile_cfg.AsrStartupEngine.SPEECHCPP),
                f"http://127.0.0.1:{speech_cfg.AUDIOCPP_SERVICE.internal_port}",
            )


if __name__ == "__main__":
    unittest.main()
