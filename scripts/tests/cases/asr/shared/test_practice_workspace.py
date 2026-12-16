"""Shared speech workspace status and media contracts without models or GPU access."""

import json
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg


class _StatusHandler(BaseHTTPRequestHandler):
    path: str


def status_handler(path: str) -> BaseHTTPRequestHandler:
    handler = _StatusHandler.__new__(_StatusHandler)
    handler.path = path
    return handler


class PracticeWorkspaceMediaTests(unittest.TestCase):
    def test_workspace_status_exposes_private_speaker_profiles(self):
        from scripts.config import speaker_profiles
        from scripts.launchers.asr.shared import http_api

        rows = [{"id": "alpha", "label": "Alpha", "voice": "alpha", "description": "Visible", "loras": []}]
        with (
            patch.object(speaker_profiles, "profiles", return_value=rows),
            patch.object(speaker_profiles, "default_speaker", return_value="alpha"),
            patch.object(http_api, "send_bytes") as send,
        ):
            self.assertTrue(
                http_api.static_get(
                    status_handler("/asr/status"), "/asr/status", profile_cfg.AsrStartupEngine.AUDIOCPP, "test"
                )
            )
        payload = json.loads(send.call_args.args[2])
        self.assertEqual(payload["speakers"], rows)
        self.assertEqual(payload["default_speaker"], "alpha")

    def test_workspace_status_reports_requested_route_models_without_switching(self):
        from scripts.launchers.asr.shared import http_api

        with (
            patch.object(http_api.practice_models, "tts_models", return_value=[{"id": "tts"}]),
            patch.object(http_api.languages, "capabilities", return_value={}) as capabilities,
            patch.object(http_api, "send_bytes"),
        ):
            self.assertTrue(
                http_api.static_get(
                    status_handler("/asr/status?tts=tts&llm=llm"),
                    "/asr/status",
                    profile_cfg.AsrStartupEngine.COHERE,
                    "test",
                    on_demand=True,
                )
            )
        capabilities.assert_called_once_with(profile_cfg.AsrStartupEngine.COHERE, tts_id="tts", llm_id="llm")

    def test_installed_speaker_loras_reach_sdcpp_and_comfyui_image_requests(self):
        from scripts.config import speaker_profiles
        from scripts.launchers.asr.shared import comfyui_generation
        from scripts.launchers.sdcpp import proxy

        loras = [{"file": "style.safetensors", "weight": 0.6}, {"file": "unknown.safetensors", "weight": 1}]
        with patch.object(speaker_profiles, "installed_loras", return_value=["style.safetensors"]):
            graph = comfyui_generation.image_graph({"prompt": "a cube", "loras": loras})
            forwarded = proxy.transform({"prompt": "a cube", "loras": loras})
            built = speech_cfg.SDCPP_PROXY_PROMPT.build("a cube", loras)
        self.assertEqual(graph["100"]["class_type"], "LoraLoader")
        self.assertEqual(graph["100"]["inputs"]["lora_name"], "style.safetensors")
        self.assertEqual(graph["100"]["inputs"]["strength_model"], 0.6)
        self.assertEqual(graph["100"]["inputs"]["model"], ["1", 0])
        self.assertEqual(graph["6"]["inputs"]["clip"], ["100", 0])
        self.assertEqual(graph["10"]["inputs"]["model"], ["100", 0])
        self.assertNotIn("101", graph)
        self.assertNotIn("loras", forwarded)
        prompt = str(forwarded["prompt"])
        self.assertTrue(prompt.startswith("<lora:style:0.6>, "))
        self.assertIn("a cube", prompt)
        self.assertNotIn("unknown", built)
        self.assertTrue(built.startswith("<lora:style:0.6>, "))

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
