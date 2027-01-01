"""Coding profiles default to the 128K repo context."""

import unittest

from scripts.config.llamacpp import profiles as profiles
from scripts.config.models import api as model_cfg
from scripts.config.shared import contexts


class Qwen4ProfileTests(unittest.TestCase):
    def test_qwen4_names_the_strata_q4_catalog_entry(self):
        label = "llm/coding_models/Qwen4-35B-A3B-UD-IQ4_XS.gguf"
        self.assertEqual(profiles.QWEN4_DEFAULTS.model, label)
        self.assertTrue(model_cfg.path(label).is_file())

    def test_every_profile_names_a_catalog_entry(self):
        """a label, not a basename: a profile follows its model to another owner group."""
        for name, profile in profiles.ALL_LLAMACPP_PROFILES.items():
            with self.subTest(name=name):
                self.assertTrue(model_cfg.path(profile.model).name.endswith(".gguf"))

    def test_all_coding_profiles_default_to_repo_work(self):
        for name, profile in profiles.LLAMACPP_PROFILES.items():
            with self.subTest(name=name):
                self.assertEqual(profile.extra_args["ctx-size"], str(contexts.REPO_WORK))

    def test_coding_profiles_default_reasoning_on_low(self):
        for name, profile in profiles.LLAMACPP_PROFILES.items():
            with self.subTest(name=name):
                self.assertEqual(profile.extra_args["reasoning-effort"], "low")
                self.assertEqual(profile.flags[-2:], ("--reasoning", "on"))

    def test_dense_profiles_refuse_fit_adjustment_and_min_offload_one_ffn_layer(self):
        self.assertEqual(profiles.GLIMMER_DEFAULTS.extra_args["fit"], "off")
        self.assertNotIn("n-cpu-ffn", profiles.GLIMMER_DEFAULTS.extra_args)
        self.assertEqual(profiles.GLIMMER_OFFLOAD.extra_args["fit"], "off")
        self.assertEqual(profiles.GLIMMER_OFFLOAD.extra_args["n-cpu-ffn"], "1")

    def test_qwen4_defaults_enable_mtp_and_ngram(self):
        self.assertEqual(profiles.QWEN4_DEFAULTS.extra_args["spec-type"], "draft-mtp,ngram-mod")
        self.assertEqual(profiles.QWEN4_DEFAULTS.extra_args["spec-draft-n-max"], "2")

    def test_dense_no_offload_refuses_when_free_vram_is_short(self):
        from types import SimpleNamespace

        from scripts.launchers.llamacpp.llamacpp import LlamaConfig

        busy = SimpleNamespace(total_mb=16177, used_mb=3000)
        idle = SimpleNamespace(total_mb=16177, used_mb=500)
        self.assertIn("Refusing to spill", LlamaConfig("glimmer").dense_fit_refusal(busy))
        self.assertEqual(LlamaConfig("glimmer").dense_fit_refusal(idle), "")
        self.assertEqual(LlamaConfig("qwen4").dense_fit_refusal(busy), "")
        self.assertEqual(LlamaConfig("glimmer-offload").dense_fit_refusal(busy), "")

    def test_dense_profiles_refuse_when_load_spills_into_shared_memory(self):
        from types import SimpleNamespace

        from scripts.launchers.llamacpp.llamacpp import DENSE_SHARED_SPILL_MB, LlamaConfig

        before = SimpleNamespace(total_mb=16177, used_mb=1036, shared_used_mb=18.0)
        fast = SimpleNamespace(total_mb=16177, used_mb=14171, shared_used_mb=18.0 + DENSE_SHARED_SPILL_MB - 100)
        spilled = SimpleNamespace(total_mb=16177, used_mb=12959, shared_used_mb=18.0 + DENSE_SHARED_SPILL_MB + 800)
        self.assertEqual(LlamaConfig("glimmer").dense_spill_refusal(before, fast), "")
        self.assertIn("shared GPU memory", LlamaConfig("glimmer").dense_spill_refusal(before, spilled))
        self.assertEqual(LlamaConfig("qwen4").dense_spill_refusal(before, spilled), "")
        self.assertIn("shared GPU memory", LlamaConfig("glimmer-offload").dense_spill_refusal(before, spilled))

    def test_dense_profiles_forbid_host_visible_vulkan_device_memory(self):
        from scripts.launchers.llamacpp.llamacpp import LlamaConfig

        self.assertEqual(LlamaConfig("glimmer").build_env.get("GGML_VK_DISABLE_HOST_VISIBLE_VIDMEM"), "1")
        self.assertEqual(LlamaConfig("glimmer-offload").build_env.get("GGML_VK_DISABLE_HOST_VISIBLE_VIDMEM"), "1")
        self.assertNotIn("GGML_VK_DISABLE_HOST_VISIBLE_VIDMEM", LlamaConfig("qwen4").build_env)

    def test_model_path_accepts_a_label_a_basename_and_an_absolute_path(self):
        from scripts.config import project_config as project_cfg
        from scripts.launchers.llamacpp.llamacpp import _model_path

        label = "llm/multilingual_models/gemma-4-E4B-it-IQ4_XS.gguf"
        absolute = model_cfg.path(label)
        self.assertEqual(_model_path(label), absolute)
        self.assertEqual(_model_path(str(absolute)), absolute)
        self.assertEqual(
            _model_path("gemma-4-E4B-it-IQ4_XS.gguf"), project_cfg.LLMS_CODING_MODELS_DIR / "gemma-4-E4B-it-IQ4_XS.gguf"
        )


if __name__ == "__main__":
    unittest.main()
