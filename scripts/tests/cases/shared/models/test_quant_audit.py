"""Quant audit classifies quant labels, bit widths and auxiliary weights."""

import unittest

from scripts.download.models import quant_audit


class QuantAuditTests(unittest.TestCase):
    def test_quant_labels_map_to_weight_bits(self):
        self.assertEqual(quant_audit._quant_bits("Q4_K_M"), 4)
        self.assertEqual(quant_audit._quant_bits("IQ3_XXS"), 3)
        self.assertEqual(quant_audit._quant_bits("Q8_0"), 8)
        self.assertEqual(quant_audit._quant_bits("BF16"), 16)
        self.assertEqual(quant_audit._quant_bits("FP8_SCALED"), 8)
        self.assertEqual(quant_audit._quant_bits("W4A8_GPTQ"), 4)
        self.assertIsNone(quant_audit._quant_bits(None))

    def test_filename_quant_reads_the_quant_token(self):
        self.assertEqual(quant_audit._filename_quant("Qwen3.5-9B-Q4_K_M.gguf"), "Q4_K_M")
        self.assertEqual(quant_audit._filename_quant("Krea-2-Turbo-Q4_K_M.gguf"), "Q4_K_M")
        self.assertEqual(quant_audit._filename_quant("qwen3vl_4b_bf16.safetensors"), "BF16")
        self.assertIsNone(quant_audit._filename_quant("wacky-3d-qwen.safetensors"))

    def test_auxiliary_weights_are_not_candidates(self):
        from scripts.config.models.types import ModelDownload

        lora = ModelDownload("imagegen", "imagegen/wacky", None, "imagegen/lora/wacky.safetensors", "")
        vae = ModelDownload("imagegen", "imagegen/wan-vae", None, "imagegen/vae/wan.safetensors", "")
        base = ModelDownload("imagegen", "imagegen/krea-q4", None, "imagegen/unet/krea-Q4_K_M.gguf", "")
        self.assertTrue(quant_audit._is_auxiliary(lora))
        self.assertTrue(quant_audit._is_auxiliary(vae))
        self.assertFalse(quant_audit._is_auxiliary(base))


if __name__ == "__main__":
    unittest.main()
