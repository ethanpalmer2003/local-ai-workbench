import csv
import unittest
from pathlib import Path

from scripts.benchmarks import amalgamate_benchmarks as summaries
from scripts.benchmarks.llamacpp import benchmark_llamacpp_profiles as benchmark
from scripts.benchmarks.llamacpp import trial
from scripts.shared.timing import timed
from scripts.tests.shared.paths import CasePaths, RunPaths
from scripts.tests.shared.process_fixtures import running_process


class ReportOutputs(unittest.TestCase):
    def test_overthink_keeps_each_profiles_transcript(self):
        with CasePaths(__file__).temporary_directory() as folder:
            output = RunPaths(Path(folder))
            output.create()
            seams = trial.RunSeams(
                require_native=lambda _label: None,
                llama_running=lambda: False,
                port_open=lambda _port: False,
                launch=lambda *_args, **_kwargs: running_process(pid=123),
                wait=lambda *_args: None,
                stop=lambda _process: None,
            )
            benchmark._overthink_profile(
                "qwen4",
                {"code": "prompt"},
                1,
                1,
                paths=output,
                seams=seams,
                post=lambda *_args: {"choices": [{"message": {"content": "answer"}}]},
            )
            self.assertEqual(len(list((output.artifacts / "overthink").glob("*.json"))), 1)

    def test_decode_measurement_requires_native_timings(self):
        sample = benchmark._completion_request(
            "unused", "prompt", 20, 1, post=lambda *_args: {"timings": {"predicted_n": 20, "predicted_ms": 500}}
        )
        self.assertEqual(sample.tokens_per_second, 40)
        with self.assertRaises(KeyError):
            benchmark._completion_request("unused", "prompt", 20, 1, post=lambda *_args: {"tokens_predicted": 20})

    def test_profile_prefill_only_reports_measured_prompt_depth(self):
        memory = {"resident": {}, "peak_process_used_mb": None, "peak_total_used_mb": None}
        short = benchmark.Sample(16, 1.0, 16.0, 32, 0.4, 0)
        rows = benchmark._decode_profile(None, "vulkan/qwen4", "qwen4", {"code": [short]}, {"code": short}, memory, [])
        self.assertEqual(rows[0]["prefill_tok_s"], "")
        self.assertEqual(rows[0]["prefill_s"], "")
        deep = benchmark.Sample(16, 1.0, 16.0, 1024, 2.0, 0)
        rows = benchmark._decode_profile(None, "vulkan/qwen4", "qwen4", {"code": [deep]}, {"code": deep}, memory, [])
        self.assertEqual(rows[0]["prefill_tok_s"], "512.0")
        self.assertEqual(rows[0]["prefill_s"], "2.00")

    def test_benchmark_does_not_replace_an_existing_server(self):
        calls: list[tuple[object, ...]] = []

        def run(*args: object, **_kwargs: object) -> benchmark.ProfileRun:
            calls.append(args)
            raise AssertionError("run_profile must not be called")

        seams = benchmark.ProfileSeams(llama_running=lambda: True, run_profile=run)
        with self.assertRaisesRegex(RuntimeError, "Stop the existing llama-server"):
            benchmark.main([], seams=seams)
        self.assertEqual(calls, [])

    def test_benchmark_failure_preserves_report_and_fails_the_command(self):
        with CasePaths(__file__).temporary_directory() as folder:
            output = RunPaths(Path(folder))
            output.create()

            def fail(*_args: object, **_kwargs: object) -> benchmark.ProfileRun:
                raise RuntimeError("server rejected options")

            seams = benchmark.ProfileSeams(output=output, llama_running=lambda: False, run_profile=fail)
            with self.assertRaisesRegex(RuntimeError, "Profile benchmark failed"):
                benchmark.main(["--profiles", "qwen4"], seams=seams)
            report = next(output.artifacts.glob("llama-benchmark-summary-*.txt"))
            self.assertIn("server rejected options", report.read_text(encoding="utf-8"))

    def test_benchmark_defaults_reference_current_profiles_and_write_reports(self):
        with CasePaths(__file__).temporary_directory() as folder:
            output = RunPaths(Path(folder))
            output.create()
            result = benchmark.ProfileRun(
                {"code": [benchmark.Sample(16, 1.0, 16.0, 32, 0.4, 0)]},
                {"code": benchmark.Sample(32, 1.0, 16.0, 32, 0.4, 0)},
                {
                    "resident": {},
                    "peak_process_used_mb": None,
                    "peak_total_used_mb": None,
                    "prefill_samples": {"code": benchmark.Sample(32, 1.0, 16.0, 32, 0.4, 0)},
                },
            )
            calls: list[str] = []

            def run(profile_name: str, *_args: object, **_kwargs: object) -> benchmark.ProfileRun:
                calls.append(profile_name)
                return result

            seams = benchmark.ProfileSeams(output=output, llama_running=lambda: False, run_profile=run)
            benchmark.main([], seams=seams)
            profiles = benchmark.ALL_LLAMACPP_PROFILES
            self.assertTrue(all(name in profiles for name in calls))
            self.assertEqual(calls, ["qwen4"])
            self.assertEqual(len(list(output.artifacts.glob("*.csv"))), 1)
            self.assertEqual(len(list(output.artifacts.glob("llama-benchmark-summary-*.txt"))), 1)

    def test_summary_collection_reads_nested_legacy_and_current_formats(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            source = root / "input" / "legacy" / "artifacts" / "summaries"
            source.mkdir(parents=True)
            (source / "llama-benchmark-summary-old.txt").write_text(
                "profile\tprompt\ttokens\tavg_seconds\ttokens_per_second\nqwen4\tcode\t12\t3\t4\n", encoding="utf-8"
            )
            (source / "llama-benchmark-summary-new.txt").write_text(
                "build/profile\tprompt\ttokens\tctx_depth\tavg_s\ttok/s\nlemonade/qwen4\tprose\t20\t1024\t2\t10\n",
                encoding="utf-8",
            )
            output = RunPaths(root / "output")
            output.create()
            rows = summaries._collect_rows(source_dirs=(root / "input",))
            csv_file, table_file = summaries._write_outputs(rows, output_paths=output)
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(row.model == "" and row.params == "" for row in rows))
            self.assertEqual({row.tok_s for row in rows}, {"4", "10"})
            self.assertEqual(csv_file.parent, output.artifacts)
            self.assertIn("10.0", table_file.read_text(encoding="utf-8"))

    def test_summary_uses_recorded_configuration_instead_of_current_defaults(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            summary = root / "llama-benchmark-summary-run.txt"
            summary.write_text("unused when the recorded CSV exists", encoding="utf-8")
            row = summaries.Row(
                "then", "lemonade", "qwen4", "original.gguf", "original.ini", "draft=4", "code", "20", "1024", "2", "10"
            )
            with (root / "llama-benchmark-csv-run.csv").open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(row.__dict__))
                writer.writeheader()
                writer.writerow(row.__dict__)
            self.assertEqual(summaries._parse_summary(summary), [row])


if __name__ == "__main__":
    with timed("shared/test_reports"):
        unittest.main()
