"""Shared speech workspace status and media contracts without models or GPU access."""

import json
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg


class _StatusHandler(BaseHTTPRequestHandler):
    path: str


def status_handler(path: str) -> BaseHTTPRequestHandler:
    handler = _StatusHandler.__new__(_StatusHandler)
    handler.path = path
    return handler


def _status_sender(sent: list[tuple[int, bytes, str]]):
    def send(_handler: object, status: int, body: bytes, content_type: str) -> None:
        sent.append((status, body, content_type))

    return send


class PracticeWorkspaceMediaTests(unittest.TestCase):
    def test_workspace_status_exposes_private_speaker_profiles(self):
        from scripts.launchers.speech.asr.shared import http_api

        rows: list[dict[str, object]] = [
            {"id": "alpha", "label": "Alpha", "voice": "alpha", "description": "Visible", "loras": []}
        ]
        sent: list[tuple[int, bytes, str]] = []
        send = _status_sender(sent)
        self.assertTrue(
            http_api.static_get(
                status_handler("/asr/status"),
                "/asr/status",
                profile_cfg.AsrStartupEngine.AUDIOCPP,
                "test",
                sender=send,
                speaker_rows=lambda: rows,
                speaker_default=lambda: "alpha",
                capability_provider=lambda *_args, **_kwargs: {},
            )
        )
        payload = json.loads(sent[0][1])
        self.assertEqual(payload["speakers"], rows)
        self.assertEqual(payload["default_speaker"], "alpha")

    def test_workspace_status_reports_requested_route_models_without_switching(self):
        from scripts.launchers.speech.asr.shared import http_api

        calls: list[tuple[object, dict[str, str]]] = []

        def capabilities(engine: object, **kwargs: str) -> dict[str, object]:
            calls.append((engine, kwargs))
            return {}

        sent: list[tuple[int, bytes, str]] = []
        send = _status_sender(sent)
        self.assertTrue(
            http_api.static_get(
                status_handler("/asr/status?tts=tts&llm=llm"),
                "/asr/status",
                profile_cfg.AsrStartupEngine.COHERE,
                "test",
                on_demand=True,
                sender=send,
                speaker_rows=lambda: [],
                speaker_default=lambda: "",
                tts_models=lambda: [{"id": "tts"}],
                capability_provider=capabilities,
            )
        )
        self.assertEqual(calls, [(profile_cfg.AsrStartupEngine.COHERE, {"tts_id": "tts", "llm_id": "llm"})])

    def test_installed_speaker_loras_reach_sdcpp_and_comfyui_image_requests(self):
        from scripts.launchers.sdcpp import proxy
        from scripts.launchers.speech.asr.shared import comfyui_generation

        loras = [{"file": "style.safetensors", "weight": 0.6}, {"file": "unknown.safetensors", "weight": 1}]
        with TemporaryDirectory() as folder:
            lora_folder = Path(folder) / "loras"
            lora_folder.mkdir()
            (lora_folder / "style.safetensors").write_bytes(b"lora")
            graph = comfyui_generation.image_graph({"prompt": "a cube", "loras": loras}, lora_folder=lora_folder)
            forwarded = proxy.transform({"prompt": "a cube", "loras": loras}, lora_folder=lora_folder)
            built = speech_cfg.SDCPP_PROXY_PROMPT.build("a cube", loras, lora_folder=lora_folder)
        self.assertEqual(graph["100"]["class_type"], "LoraLoader")
        self.assertEqual(graph["100"]["inputs"]["lora_name"], "style.safetensors")
        self.assertEqual(graph["100"]["inputs"]["strength_model"], 0.6)
        self.assertEqual(graph["100"]["inputs"]["model"], ["1", 0])
        self.assertEqual(graph["6"]["inputs"]["clip"], ["100", 0])
        self.assertEqual(graph["10"]["inputs"]["model"], ["100", 0])
        self.assertNotIn("101", graph)
        self.assertNotIn("loras", forwarded)
        prompt = str(forwarded["prompt"])
        self.assertNotIn("<lora:", prompt)
        self.assertIn("a cube", prompt)
        native = json.loads(prompt.split("<sd_cpp_extra_args>")[1].split("</sd_cpp_extra_args>")[0])
        self.assertEqual(Path(str(native["lora"][0]["path"])).name, "style.safetensors")
        self.assertEqual(native["lora"][0]["multiplier"], 0.6)
        self.assertNotIn("unknown", built)
        self.assertTrue(built.startswith("<lora:style:0.6>, "))

    def test_loras_reach_non_nova_models_as_structured_native_entries(self):
        from scripts.launchers.sdcpp import proxy

        original = proxy._fetch_capabilities_json
        proxy._fetch_capabilities_json = lambda: None
        proxy._CAP_CACHE.update(at=0.0, support=None)
        try:
            with TemporaryDirectory() as folder:
                lora_folder = Path(folder) / "loras"
                lora_folder.mkdir()
                (lora_folder / "style.safetensors").write_bytes(b"lora")
                forwarded = proxy.transform(
                    {
                        "prompt": "<lora:taglora:1.5> a cube",
                        "model": "flux3-klein-q4",
                        "loras": [{"file": "style.safetensors", "weight": 0.5}],
                    },
                    lora_folder=lora_folder,
                )
        finally:
            proxy._fetch_capabilities_json = original
            proxy._CAP_CACHE.update(at=0.0, support=None)
        prompt = str(forwarded["prompt"])
        self.assertNotIn("<lora:", prompt)
        self.assertNotIn("loras", forwarded)
        native = json.loads(prompt.split("<sd_cpp_extra_args>")[1].split("</sd_cpp_extra_args>")[0])
        self.assertEqual(
            [(Path(str(row["path"])).name, row["multiplier"]) for row in native["lora"]],
            [("style.safetensors", 0.5), ("taglora.safetensors", 1.5)],
        )

    def test_the_prompt_wrapper_and_defaults_apply_to_nova_only(self):
        from scripts.launchers.sdcpp import proxy

        forwarded = proxy.transform({"prompt": "a cube", "model": "qwen-image-2-1-turbo-q4", "loras": []})
        self.assertEqual(forwarded["prompt"], "a cube")
        self.assertNotIn("negative_prompt", forwarded)
        self.assertNotIn("loras", forwarded)

    def test_a_model_without_a_steps_default_gets_the_one_step_sentinel(self):
        from scripts.launchers.sdcpp import proxy

        original = proxy._fetch_capabilities_json
        proxy._fetch_capabilities_json = lambda: None
        proxy._CAP_CACHE.update(at=0.0, support=None)
        try:
            forwarded = proxy.transform({"prompt": "a cube", "model": "flux3-klein-q4", "loras": []})
        finally:
            proxy._fetch_capabilities_json = original
            proxy._CAP_CACHE.update(at=0.0, support=None)
        self.assertNotIn("loras", forwarded)
        native = json.loads(str(forwarded["prompt"]).split("<sd_cpp_extra_args>")[1].split("</sd_cpp_extra_args>")[0])
        self.assertEqual(native["sample_params"]["sample_steps"], 1)

    def test_sampling_options_are_packed_for_every_model(self):
        from scripts.launchers.sdcpp import proxy

        original = proxy._fetch_capabilities_json
        proxy._fetch_capabilities_json = lambda: None
        proxy._CAP_CACHE.update(at=0.0, support=None)
        try:
            for model in ("flux3-klein-q4", "qwen-image-2-1-turbo-q4"):
                with self.subTest(model=model):
                    forwarded = proxy.transform(
                        {"prompt": "a cube", "model": model, "steps": 7, "cfg_scale": 3.0, "seed": 9}
                    )
                    native = json.loads(
                        str(forwarded["prompt"]).split("<sd_cpp_extra_args>")[1].split("</sd_cpp_extra_args>")[0]
                    )
                    self.assertEqual(native["sample_params"]["sample_steps"], 7)
                    self.assertEqual(native["sample_params"]["guidance"]["txt_cfg"], 3.0)
                    self.assertEqual(native["seed"], 9)
        finally:
            proxy._fetch_capabilities_json = original
            proxy._CAP_CACHE.update(at=0.0, support=None)

    def test_an_unsupported_sampler_warns_and_is_dropped(self):
        import contextlib
        import io

        from scripts.launchers.sdcpp import proxy

        fake = {
            "defaults": {
                "negative_prompt": "",
                "seed": None,
                "clip_skip": None,
                "sample_params": {
                    "sample_steps": None,
                    "sample_method": None,
                    "scheduler": None,
                    "guidance": {"txt_cfg": None},
                },
            },
            "samplers": ["euler"],
            "schedulers": ["discrete"],
        }
        original = proxy._fetch_capabilities_json
        proxy._fetch_capabilities_json = lambda: fake
        proxy._CAP_CACHE.update(at=0.0, support=None)
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                forwarded = proxy.transform(
                    {"prompt": "a cube", "model": "flux3-klein-q4", "sampler_name": "bogus", "steps": 7}
                )
        finally:
            proxy._fetch_capabilities_json = original
            proxy._CAP_CACHE.update(at=0.0, support=None)
        self.assertIn("bogus", output.getvalue())
        native = json.loads(str(forwarded["prompt"]).split("<sd_cpp_extra_args>")[1].split("</sd_cpp_extra_args>")[0])
        self.assertNotIn("sample_method", native.get("sample_params", {}))
        self.assertEqual(native["sample_params"]["sample_steps"], 7)

    def test_a_dead_comfyui_fails_the_poll_loudly(self):
        from scripts.launchers.speech.asr.shared import comfyui_generation

        refused = comfyui_generation.requests.ConnectionError("refused")

        def fetcher(*_args: object, **_kwargs: object) -> object:
            raise refused

        with self.assertRaisesRegex(RuntimeError, "stopped answering while polling"):
            comfyui_generation.wait("http://127.0.0.1:18188", "prompt-1", fetcher=fetcher)

    def test_a_video_output_is_read_from_the_images_key(self):
        from scripts.launchers.speech.asr.shared import comfyui_generation

        entry = {"outputs": {"23": {"images": [{"filename": "clip.mp4", "subfolder": "", "type": "output"}]}}}
        self.assertEqual(comfyui_generation.output_file(entry, "videogen")["filename"], "clip.mp4")

    def test_webp_conversion_keeps_generation_metadata(self):
        from io import BytesIO

        from PIL import Image, PngImagePlugin

        from scripts.shared.image_formats import webp_bytes

        info = PngImagePlugin.PngInfo()
        info.add_text("parameters", "a cube\nSteps: 4, Sampler: euler, Seed: 42")
        source = BytesIO()
        Image.new("RGB", (2, 2), "red").save(source, format="PNG", pnginfo=info)
        converted = Image.open(BytesIO(webp_bytes(source.getvalue())))
        description = converted.getexif().get(270, b"")
        if isinstance(description, bytes):
            description = description.decode("utf-8")
        self.assertIn("a cube", description)
        self.assertIn("Seed: 42", description)

    def test_a_comfyui_image_is_saved_as_webp(self):
        from scripts.launchers.speech.asr.shared import comfyui_generation
        from scripts.shared.image_formats import webp_bytes
        from scripts.tests.shared.media_fixtures import PLACEHOLDER_PNG

        for backend, model_key in (
            ("comfyui-image", "nova3d"),
            ("comfyui-flux3", "flux3klein/distilled"),
            ("comfyui-qwen21", "qwen21/turbo"),
        ):
            with self.subTest(backend=backend), TemporaryDirectory() as folder:
                result = comfyui_generation.generate(
                    "http://127.0.0.1:8188",
                    {"backend": backend, "prompt": "cube"},
                    Path(folder),
                    submit_fn=lambda *_args, **_kwargs: "prompt-1",
                    wait_fn=lambda *_args, **_kwargs: {},
                    output_fn=lambda *_args, **_kwargs: {"filename": "image.png"},
                    fetch_fn=lambda *_args, **_kwargs: PLACEHOLDER_PNG,
                )
                saved = list((Path(folder) / "images" / model_key).glob("*.webp"))
                self.assertEqual(len(saved), 1)
                self.assertEqual(saved[0].read_bytes(), webp_bytes(PLACEHOLDER_PNG))
                self.assertEqual(result["image"]["filename"], saved[0].name)
                self.assertEqual(result["image"]["mime"], "image/webp")
