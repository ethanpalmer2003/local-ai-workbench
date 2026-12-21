"""The video comparison builds one matched image-to-video workload for every arm."""

import unittest
from pathlib import Path

from scripts.benchmarks.media_inputs.sdcpp import video_backend_compare as compare


class VideoBackendCompareTests(unittest.TestCase):
    def test_the_comfy_graph_is_image_to_video_with_the_benchmark_frame(self):
        graph = compare._comfy_i2v_graph("a cube", 43)
        types = {node["class_type"] for node in graph.values()}
        self.assertIn("LTXVImgToVideoInplace", types)
        load = next(node for node in graph.values() if node["class_type"] == "LoadImage")
        self.assertEqual(load["inputs"]["image"], compare.INPUT_NAME)
        noise = next(node for node in graph.values() if node["class_type"] == "RandomNoise")
        self.assertEqual(noise["inputs"]["noise_seed"], 43)
        decode = next(node for node in graph.values() if node["class_type"] == "VAEDecodeTiled")
        temporal = graph[str(decode["inputs"]["temporal_size"][0])]
        self.assertEqual(temporal["inputs"]["values.a"], 16)

    def test_the_sdcli_command_carries_the_same_workload(self):
        _directory, command, _env = compare._sdcli_command("vulkan", 42, Path("out.mp4"), Path("frame.png"))
        joined = " ".join(command)
        self.assertIn("vid_gen", command)
        self.assertIn("off,diffusion=flash", command)
        self.assertIn(str(compare.FRAMES), command)
        self.assertIn("euler_a", command)
        self.assertIn("--init-img", command)
        self.assertIn("ltx-2.5-video-vae-conv-bf16-unsloth.safetensors", joined)
        self.assertIn("gemma4-12b-with-proj-ltx-2.5-Q5_K_M.gguf", joined)


if __name__ == "__main__":
    unittest.main()
