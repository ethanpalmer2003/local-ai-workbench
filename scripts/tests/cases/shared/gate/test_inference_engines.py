"""Avalon adapter contract and normalized result semantics. No model or GPU required."""

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.benchmarks.inference_engines.engines import avalon
from scripts.benchmarks.inference_engines.engines.avalon import AvalonEngine
from scripts.benchmarks.inference_engines.engines.base import RunSpec, _failed, _skipped
from scripts.config.shared import contexts


class InferenceEngines(unittest.TestCase):
    def test_avalon_serves_the_strata_weights_without_speculation(self):
        argv = avalon.command(Path("avalon.log"))
        model = Path(argv[argv.index("-m") + 1])
        self.assertEqual(model.name, "Swift-Qwen3.8-Flash-Next-GSQ-RCO-IQ2_XS-00001-of-00002.gguf")
        self.assertEqual(argv[argv.index("--spec-type") + 1], "draft-mtp")
        self.assertEqual(argv[argv.index("-c") + 1], str(contexts.REPO_LIGHT))
        self.assertEqual(Path(argv[argv.index("-md") + 1]).name, "mtp-Qwen3.8-Flash-Next-shared-IQ3K-IQ4NL-FR65k.gguf")
        self.assertEqual(argv[argv.index("--moe-cache") + 1], "auto")
        self.assertEqual(argv[argv.index("--cache-ram") + 1], avalon.CACHE_RAM_MIB)
        self.assertEqual(avalon.ENV["GGML_CUDA_MOE_CACHE_MIN_EXPERT_KB"], "1")

    def test_missing_avalon_install_is_skipped(self):
        missing = str(Path("missing/llama-server.exe"))
        with patch.dict(os.environ, {"AVALON_SERVER": missing}):
            ready, reason = AvalonEngine().available(RunSpec("avalon/strata"))
        self.assertFalse(ready)
        self.assertIn("not installed", reason)

    def test_skipped_and_failed_results_are_not_measurements(self):
        spec = RunSpec("demo", model="m")
        self.assertEqual(_skipped("hipfire", spec, "Linux only").status, "skipped")
        self.assertEqual(_skipped("hipfire", spec, "Linux only").decode_tokens_per_second, None)
        failure = _failed("llamacpp", spec, RuntimeError("boom"))
        self.assertEqual(failure.status, "failed")
        self.assertEqual(failure.reason, "boom")

    def test_a_draft_gate_is_sent_only_when_it_is_open(self):
        from scripts.benchmarks.llamacpp.benchmark_ngram import Candidate

        ungated = Candidate("mtp2-p0", mtp=2, minimum=48)
        self.assertNotIn("spec-draft-p-min", ungated.options())
        gated = Candidate("mtp2-p0.6", mtp=2, p_min=0.6, minimum=48)
        self.assertEqual(gated.options()["spec-draft-p-min"], "0.6")
        self.assertEqual(gated.options()["spec-draft-n-max"], "2")

    def test_a_correct_rewrite_followed_by_reasoning_still_grades_correct(self):
        """at depth the model keeps talking after the function it got right."""
        from scripts.benchmarks.llamacpp.benchmark_ngram import _rewrite_correct

        expected = "def f(x):\n    return x + 1\n"
        answer = expected + "\n<think>\nThe user wants me to rewrite only the function...\n"
        self.assertTrue(_rewrite_correct(answer, expected))
        self.assertFalse(_rewrite_correct("def f(x):\n    return x + 2\n", expected))
        self.assertFalse(_rewrite_correct("", expected))


if __name__ == "__main__":
    unittest.main()
