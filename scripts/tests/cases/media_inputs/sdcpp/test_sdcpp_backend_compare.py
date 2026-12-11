"""The sd.cpp comparison body carries the shared defaults in its native extra-args form."""

import json
import unittest

from scripts.benchmarks.media_inputs.sdcpp import sdcpp_backend_compare as compare
from scripts.launchers import launcher_config as cfg


class SdcppBackendCompareTests(unittest.TestCase):
    def test_the_request_body_carries_the_shared_defaults(self):
        defaults = cfg.SDCPP_REQUEST_DEFAULTS
        body = compare.request_body("a cabin")
        self.assertEqual(body["size"], f"{defaults['width']}x{defaults['height']}")
        self.assertIn("a cabin", body["prompt"])
        native = json.loads(body["prompt"].split("<sd_cpp_extra_args>")[1].split("</sd_cpp_extra_args>")[0])
        self.assertEqual(native["negative_prompt"], defaults["negative_prompt"])
        self.assertEqual(native["clip_skip"], defaults["clip_skip"])
        self.assertEqual(native["sample_params"]["sample_steps"], defaults["steps"])
        self.assertEqual(native["sample_params"]["guidance"]["txt_cfg"], defaults["cfg_scale"])


if __name__ == "__main__":
    unittest.main()
