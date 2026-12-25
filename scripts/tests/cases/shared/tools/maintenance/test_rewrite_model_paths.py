"""Config path rewrites replace moved data prefixes without touching longer names."""

import unittest

from scripts.tools.maintenance import rewrite_model_paths


class RewriteModelPathsTests(unittest.TestCase):
    def test_prefixes_rewrite_in_both_separators_and_keep_boundaries(self):
        pairs = rewrite_model_paths._parse_pairs(["data/huggingface/models/llm=data/llm"])
        text = '{"a": "{AI_ROOT}/data/huggingface/models/llm/chat_models/x.gguf"}\n'
        expected = '{"a": "{AI_ROOT}/data/llm/chat_models/x.gguf"}\n'
        self.assertEqual(rewrite_model_paths._rewrite_text(text, pairs), expected)
        windows = r'"C:/AI/data\huggingface\models\llm\x.gguf"' + "\n"
        self.assertIn(r"data\llm\x.gguf", rewrite_model_paths._rewrite_text(windows, pairs))
        self.assertEqual(
            rewrite_model_paths._rewrite_text('"data/huggingface/models/llama"', pairs),
            '"data/huggingface/models/llama"',
        )

    def test_pairs_sort_longest_first(self):
        pairs = rewrite_model_paths._parse_pairs(["data/llm=data/new", "data/llm/strata=data/strata"])
        self.assertEqual(pairs[0][0], "data/llm/strata")

    def test_invalid_pair_is_rejected(self):
        with self.assertRaises(ValueError):
            rewrite_model_paths._parse_pairs(["missing-equals"])


if __name__ == "__main__":
    unittest.main()
