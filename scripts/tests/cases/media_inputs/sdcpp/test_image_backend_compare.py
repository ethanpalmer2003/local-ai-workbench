"""The ComfyUI arm of the image comparison samples with the sd.cpp request defaults."""

import unittest

from scripts.benchmarks.media_inputs.sdcpp import image_backend_compare as compare
from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.speech.asr.shared import comfyui_generation


class ImageBackendCompareTests(unittest.TestCase):
    def test_the_comfy_request_mirrors_the_sdcpp_defaults(self):
        defaults = speech_cfg.SDCPP_REQUEST_DEFAULTS
        request = compare._comfy_request("a cabin", 43)
        self.assertEqual(request["width"], defaults["width"])
        self.assertEqual(request["height"], defaults["height"])
        self.assertEqual(request["steps"], defaults["steps"])
        self.assertEqual(request["cfg_scale"], defaults["cfg_scale"])
        self.assertEqual(request["sampler_name"], "euler_ancestral")
        self.assertEqual(request["negative"], defaults.get("negative_prompt", ""))
        self.assertEqual(request["seed"], 43)

    def test_the_comfy_graph_carries_the_mapped_sampler(self):
        graph = comfyui_generation.image_graph(compare._comfy_request("a cabin", 43))
        self.assertEqual(graph["10"]["inputs"]["sampler_name"], "euler_ancestral")
        self.assertEqual(graph["10"]["inputs"]["cfg"], speech_cfg.SDCPP_REQUEST_DEFAULTS["cfg_scale"])


if __name__ == "__main__":
    unittest.main()
