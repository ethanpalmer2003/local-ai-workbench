"""Normalized inference benchmark result semantics. No model or GPU required."""

import unittest

from scripts.benchmarks.inference_engines.engines.base import RunSpec, _failed, _skipped


class InferenceEngines(unittest.TestCase):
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
