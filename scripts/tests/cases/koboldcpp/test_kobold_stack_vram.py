"""Probe worker arguments and existing-service safety. No model launch."""

import base64
import json
import unittest
from pathlib import Path

from scripts.benchmarks.koboldcpp import kobold_stack_vram as probe
from scripts.launchers.koboldcpp import kobold
from scripts.launchers.runtime import shared_gpu
from scripts.launchers.sdcpp import server as sdcpp
from scripts.tests.shared.media_fixtures import PLACEHOLDER_PNG
from scripts.tests.shared.paths import CasePaths


class StackProbeTests(unittest.TestCase):
    def test_shared_kobold_offloads_layers_without_changing_standalone(self):
        shared = kobold.server_command("shared")
        self.assertEqual(shared[shared.index("--gpulayers") + 1], "16")
        self.assertEqual(shared[shared.index("--contextsize") + 1], "16384")
        self.assertEqual(shared[shared.index("--quantkv") + 1], "q8_0")
        self.assertNotIn("--gpulayers", kobold.server_command())
        self.assertNotIn("gpulayers", probe.speech_cfg.KOBOLDCPP_KCPPS_ARGS)

    def test_text_workload_uses_chat_and_records_usage(self):
        text = "The teammate waited quietly beside the trees while we watched the distant facility. " * 2
        response = {"choices": [{"message": {"content": text}}], "usage": {"completion_tokens": 40}}
        requests: list[tuple[str, dict[str, object], float | None]] = []

        def fake_request(url: str, payload: dict[str, object], *, timeout: float | None = None):
            requests.append((url, payload, timeout))
            return 200, json.dumps(response).encode(), "application/json"

        with CasePaths(__file__).temporary_directory() as folder:
            paths = probe.RunPaths(Path(folder))
            paths.create()
            self.assertEqual(probe._generate("text", paths, "test", request_fn=fake_request), text.strip())
            result = json.loads((paths.artifacts / "test-text-result.json").read_text())
        self.assertTrue(requests[0][0].endswith("/v1/chat/completions"))
        self.assertEqual(requests[0][1]["max_tokens"], 128)
        self.assertEqual(result["response"]["usage"]["completion_tokens"], 40)

    def test_audio_and_image_kinds_report_no_reply_text(self):
        image = {"data": [{"b64_json": base64.b64encode(PLACEHOLDER_PNG).decode("ascii")}]}
        with CasePaths(__file__).temporary_directory() as folder:
            paths = probe.RunPaths(Path(folder))
            paths.create()
            self.assertIsNone(
                probe._generate("audio", paths, "audio", speech_fn=lambda _text, _timeout: {"pcm": b"\x01\x00" * 1600})
            )
            self.assertIsNone(
                probe._generate(
                    "image",
                    paths,
                    "image",
                    request_fn=lambda *_args, **_kwargs: (200, json.dumps(image).encode(), "application/json"),
                    expected_dimensions=(1, 1),
                )
            )

    def test_shared_image_flags_do_not_affect_standalone(self):
        commands: list[list[str]] = []

        def launcher(command: list[str], **_kwargs: object) -> object:
            commands.append(command)
            return object()

        def image_args(_binary: Path) -> tuple[str, ...]:
            return ("--backend", "Vulkan0,te=cpu", "--vae-tiling", "--vae-tile-size", "512x512")

        sdcpp.launch(extra_args=["--usage-profile", "shared"], launch_process_fn=launcher, image_args_fn=image_args)
        shared = commands[0]
        self.assertIn("Vulkan0,te=cpu", shared)
        self.assertIn("512x512", shared)
        self.assertNotIn("--usage-profile", shared)
        sdcpp.launch(launch_process_fn=launcher)
        standalone = commands[1]
        self.assertNotIn("--vae-tiling", standalone)
        self.assertNotIn("Vulkan0,te=cpu", standalone)

    def test_the_shared_image_flags_offload_weights_to_cpu(self):
        from types import SimpleNamespace

        from scripts.launchers.runtime import shared_gpu

        original = shared_gpu.gpu_selection.device_for_binary
        shared_gpu.gpu_selection.device_for_binary = lambda _binary: SimpleNamespace(id="Vulkan0")
        try:
            args = shared_gpu.image_args(Path("sd-server.exe"))
        finally:
            shared_gpu.gpu_selection.device_for_binary = original
        self.assertIn("--offload-to-cpu", args)
        self.assertIn("Vulkan0,te=cpu", args)

    def test_audio_profile_preserves_native_source_and_unsupported_family(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            source = root / "base.json"
            config = {
                "models": [
                    {"id": "breeze", "family": "breeze_tts", "path": "breeze.gguf"},
                    {
                        "id": "drama",
                        "family": "fish_drama3",
                        "path": "drama.gguf",
                        "session_options": {"fish_drama3.context_length": 2048},
                    },
                ]
            }
            source.write_text(json.dumps(config))
            generated = shared_gpu.audio_config(source, 18888, device_index=0, generated_dir=root / "generated")
            effective = json.loads(generated.read_text())
            self.assertEqual(json.loads(source.read_text()), config)
            self.assertNotIn("session_options", effective["models"][0])
            self.assertEqual(
                effective["models"][1]["session_options"],
                {"fish_drama3.context_length": 2048, "fish_drama3.cpu_expert_layers": 40},
            )
            self.assertTrue(Path(effective["models"][0]["path"]).is_absolute())

    def test_worker_options_are_not_forwarded_to_backend(self):
        observed: list[tuple[str, list[str]]] = []
        argv = ["probe", "--worker", "audio"]

        def worker(name: str) -> None:
            observed.append((name, argv.copy()))

        probe.main(["--worker", "audio"], worker_fn=worker, sys_argv=argv)
        self.assertEqual(observed, [("audio", ["probe"])])

    def test_existing_service_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "existing services will not be replaced"):
            probe.backends.require_free("audio", is_listening=lambda _port: True)


if __name__ == "__main__":
    unittest.main()
