import ast
import json
import unittest
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from scripts.benchmarks.llamacpp import benchmark_ngram as benchmark
from scripts.benchmarks.llamacpp import benchmark_speedbench, trial
from scripts.benchmarks.shared.reporting import context_category
from scripts.config.llamacpp.profiles import QWEN4_DEFAULTS
from scripts.tests.shared.paths import CasePaths, RunPaths
from scripts.tests.shared.process_fixtures import running_process


class NgramWorkloads(unittest.TestCase):
    def test_a_rewrite_grades_true_when_the_instruction_is_echoed_above_the_function(self):
        expected = "def f(record):\n    return record['amount']\n"
        answer = (
            "Rewrite the function below, changing negative amount to invalid amount.\n\n"
            "def f(record):\n    return record['amount']\n"
        )
        self.assertTrue(benchmark._rewrite_correct(answer, expected))

    def test_a_rewrite_grades_false_for_a_different_function(self):
        expected = "def f(record):\n    return record['amount']\n"
        answer = "def f(record):\n    return record['other']\n"
        self.assertFalse(benchmark._rewrite_correct(answer, expected))

    def test_a_rewrite_answer_gets_room_beyond_the_shared_output_budget(self):
        rewrite = benchmark.Workload("rewrite", "prompt", 0, "expected", output_tokens=256)
        self.assertGreater(rewrite.output_tokens or 128, 128)

    def test_speedbench_retains_completed_round_when_next_round_is_interrupted(self):
        @dataclass
        class Sample:
            category: str = "coding"

        @dataclass
        class Result:
            ok: bool = True
            latency_s: float = 1
            predicted_per_second: float = 20
            prompt_tokens: int = 10

        with CasePaths(__file__).temporary_directory() as folder:
            output = RunPaths(Path(folder))
            output.create()
            conf = SimpleNamespace(
                port=9931,
                alias="test",
                build_dir=Path(folder),
                model=Path(folder) / "unused.gguf",
                ini_overrides={},
                build_env={},
                profile=QWEN4_DEFAULTS,
                build_cmd=lambda _log: ["unused"],
            )
            answers: list[Result | BaseException] = [Result(), Result(), KeyboardInterrupt()]

            def run_one(*_args: object) -> Result:
                answer = answers.pop(0)
                if isinstance(answer, BaseException):
                    raise answer
                return answer

            def post(*_args: object) -> dict[str, Any]:
                return {"content": "ok"}

            bench: dict[str, Any] = {"load_samples": lambda _: [Sample()], "run_one": run_one}
            server = trial.RunSeams(
                require_native=lambda _label: None,
                llama_running=lambda: False,
                port_open=lambda _port: False,
                launch=lambda *_args, **_kwargs: running_process(pid=12345),
                wait=lambda *_args, **_kwargs: None,
                stop=lambda _process: None,
            )
            seams = benchmark_speedbench.MainSeams(
                argv=["--repeats", "2"],
                bench_loader=lambda _path: bench,
                config=lambda: conf,
                paths=lambda _file: SimpleNamespace(new_run=lambda: output),
                post=post,
                environ={},
                free_session=lambda: None,
                server=server,
            )
            with self.assertRaises(KeyboardInterrupt):
                benchmark_speedbench.main(seams)
            evidence = json.loads((output.artifacts / "results.json").read_text(encoding="utf-8"))
            self.assertEqual(len(evidence["rounds"]), 1)
            report = json.loads((output.artifacts / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "interrupted")

    def test_rewrite_grading_rejects_extra_functions_and_wrong_edits(self):
        source = benchmark._source_block(9000)
        expected = source.replace("negative amount", "invalid amount")
        self.assertTrue(benchmark._rewrite_correct(expected, expected))
        self.assertTrue(benchmark._rewrite_correct(expected + "\nI changed the message.\n" + expected, expected))
        self.assertFalse(benchmark._rewrite_correct(source, expected))
        self.assertFalse(benchmark._rewrite_correct(expected + benchmark._source_block(9001), expected))
        self.assertFalse(benchmark._rewrite_correct("not python !", expected))
        self.assertIsInstance(ast.parse(expected), ast.Module)

    def test_context_labels_use_actual_depth(self):
        self.assertEqual(context_category(15), "low-context")
        self.assertEqual(context_category(4096), "medium-context")
        self.assertEqual(context_category(16497), "medium-context")
        self.assertEqual(context_category(32768), "high-context")

    def test_mini_mode_selects_the_smoke_settings(self):
        args = benchmark._build_parser().parse_args(["--mini"])
        settings = benchmark._settings_from_args(args)
        self.assertEqual((settings.rounds, settings.context_tokens, settings.timeout), (1, 1024, 600))
        self.assertEqual(args.candidates, ["current"])

    def test_reference_context_is_token_sized_without_launching(self):
        calls: list[tuple[str, dict[str, object]]] = []

        def post(url: str, payload: Mapping[str, object], timeout: float) -> dict[str, Any]:
            calls.append((url, dict(payload)))
            if url.endswith("/tokenize"):
                return {"tokens": list(range(200))}
            return {"content": "code"}

        rows = benchmark._workloads("http://unused", benchmark.Settings(context_tokens=100), 0, {}, post=post)
        self.assertEqual(calls[1][1], {"tokens": list(range(100))})
        self.assertEqual(rows[1].requested_depth, 100)
        self.assertIn("invalid amount", rows[1].expected or "")
        self.assertNotEqual(rows[0].prompt, rows[1].prompt)
        self.assertTrue(rows[1].prompt.endswith("Rewritten function:\n"))
        self.assertEqual(rows[1].stop, ("\n# File:",))
        self.assertEqual(rows[0].stop, ())


if __name__ == "__main__":
    unittest.main()
