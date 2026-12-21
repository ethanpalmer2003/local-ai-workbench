"""Model-free checks for the MiniMax H3 Pika benchmark graphs."""

import unittest

from scripts.benchmarks.media_inputs.comfyui import minimax_h3_video as runner


class MiniMaxGraphTests(unittest.TestCase):
    def test_turbo_uses_four_step_euler_with_video_shift_six(self) -> None:
        graph = runner._build_graph("turbo", image="1.jpg", prompt="a girl turns around", prefix="video/test")
        self.assertEqual(graph["6"]["inputs"]["lora_name"], runner.LORAS["turbo"])
        self.assertEqual(graph["7"]["inputs"], {"model": ["6", 0], "shift_video": 6.0, "shift_audio": 3.0})
        self.assertEqual(graph["11"]["inputs"]["sampler_name"], "euler")
        self.assertEqual(
            graph["12"],
            {
                "class_type": "BasicScheduler",
                "inputs": {"model": ["7", 0], "scheduler": "simple", "steps": 4, "denoise": 1.0},
            },
        )

    def test_flex_uses_lcm_and_pika_manual_sigmas_with_video_shift_twelve(self) -> None:
        graph = runner._build_graph("flex", image="1.jpg", prompt="a girl turns around", prefix="video/test")
        self.assertEqual(graph["6"]["inputs"]["lora_name"], runner.LORAS["flex"])
        self.assertEqual(graph["7"]["inputs"], {"model": ["6", 0], "shift_video": 12.0, "shift_audio": 3.0})
        self.assertEqual(graph["11"]["inputs"]["sampler_name"], "lcm")
        self.assertEqual(graph["12"], {"class_type": "ManualSigmas", "inputs": {"sigmas": runner.FLEX_SIGMAS}})

    def test_shared_workload_matches_the_overlay_comparison(self) -> None:
        graph = runner._build_graph("turbo", image="1.jpg", prompt="a girl turns around", prefix="video/test")
        self.assertEqual(graph["8"]["inputs"]["width"], 416)
        self.assertEqual(graph["8"]["inputs"]["height"], 544)
        self.assertEqual(graph["8"]["inputs"]["length"], 243)
        self.assertEqual(graph["9"]["inputs"]["noise_seed"], 42)
        self.assertEqual(graph["2"]["inputs"]["unet_name"], runner.DITS["ud-q3-xl"])
        self.assertEqual(graph["3"]["inputs"]["clip_name"], runner.ENCODER)
        graph = runner._build_graph(
            "turbo", image="1.jpg", prompt="a girl turns around", prefix="video/test", unet=runner.DITS["q4-k"]
        )
        self.assertEqual(graph["2"]["inputs"]["unet_name"], runner.DITS["q4-k"])


if __name__ == "__main__":
    unittest.main()
