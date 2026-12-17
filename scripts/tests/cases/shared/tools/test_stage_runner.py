"""Generic stage runner: progress parsing, skip detection and the slow marks."""

import contextlib
import io
import queue
import unittest

from scripts.shared.cli import safe_console
from scripts.tools import stage_runner


class StageRunnerTests(unittest.TestCase):
    def test_progress_lines_report_target_counts(self) -> None:
        self.assertEqual(stage_runner._parse_progress("[PROGRESS] launchers [##--] 2/6 kobold"), (2, 6, "kobold"))
        self.assertEqual(stage_runner._parse_progress("[PROGRESS] backends [####----] 4/8 gemma"), (4, 8, "gemma"))
        self.assertIsNone(stage_runner._parse_progress("[TIME] kobold: 16.580s"))

    def test_skip_lines_name_their_stage(self) -> None:
        self.assertEqual(stage_runner._skipped("[SKIP] launchers: sources unchanged"), "launchers")
        self.assertEqual(stage_runner._skipped("[SKIP] backends: sources unchanged"), "backends")
        self.assertEqual(stage_runner._skipped("[SKIP] kobold: target not installed"), "kobold")
        self.assertIsNone(stage_runner._skipped("[TIME] kobold: 16.580s"))

    def test_carriage_return_updates_arrive_as_separate_lines(self) -> None:
        lines: queue.Queue[str | None] = queue.Queue()
        stage_runner._reader(io.StringIO("check 1/3\rcheck 2/3\rcheck 3/3\r"), lines)
        seen = []
        while (line := lines.get_nowait()) is not None:
            seen.append(line)
        self.assertEqual(seen, ["check 1/3", "check 2/3", "check 3/3"])

    def test_stream_mode_keeps_blank_separator_lines(self) -> None:
        self.assertTrue(stage_runner._echoed(""))
        self.assertTrue(stage_runner._echoed("=== OTHER ==="))
        self.assertFalse(stage_runner._echoed("[PROGRESS] launchers [##--] 2/6 kobold"))

    def test_slow_and_failed_stages_are_marked(self) -> None:
        stage = stage_runner.Stage("gate", "scripts.review", typical=55, high=80)
        self.assertEqual(stage_runner._mark(stage_runner.Result("gate", "ok", 95.0), stage), "SLOW")
        self.assertEqual(stage_runner._mark(stage_runner.Result("gate", "ok", 54.0), stage), "OK")
        self.assertEqual(stage_runner._mark(stage_runner.Result("gate", "failed", 3.0), stage), "FAIL")
        self.assertEqual(stage_runner._mark(stage_runner.Result("gate", "skipped", 0.1), stage), "SKIP")

    def test_describe_reports_the_outcome(self) -> None:
        stage = stage_runner.Stage("gate", "scripts.review", typical=55, high=80)
        self.assertIn("[WARN]", stage_runner._describe(stage_runner.Result("gate", "ok", 95.0), stage))
        self.assertIn("[OK]", stage_runner._describe(stage_runner.Result("gate", "ok", 54.0), stage))
        self.assertIn("[SKIP]", stage_runner._describe(stage_runner.Result("gate", "skipped", 0.1), stage))

    def test_a_stage_is_capped_at_twice_its_high_mark(self) -> None:
        """a very fast stage keeps a floor, so a cold start is not mistaken for a freeze."""
        stage = stage_runner.Stage("gate", "scripts.review", typical=55, high=80)
        self.assertEqual(stage_runner._limit_for(stage), 160.0)
        tiny = stage_runner.Stage("quick", "scripts.review", typical=1, high=5)
        self.assertEqual(stage_runner._limit_for(tiny), stage_runner.MINIMUM_LIMIT)
        explicit = stage_runner.Stage("gate", "scripts.review", typical=55, high=80, limit=42)
        self.assertEqual(stage_runner._limit_for(explicit), 42.0)

    def test_the_one_stage_cli_accepts_an_explicit_limit(self) -> None:
        stage = stage_runner._stage_from_argv(["pkg.module", "--stage-limit", "90", "--check"])
        self.assertEqual((stage.key, stage.limit, stage.arguments), ("module", 90.0, ("--check",)))

    def test_a_single_stage_summary_does_not_repeat_the_result(self) -> None:
        stages = (stage_runner.Stage("gate", "scripts.review", typical=1, high=2),)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            stage_runner._summary([stage_runner.Result("gate", "ok", 1.0)], stages)
        self.assertEqual(output.getvalue(), "")

    def test_a_multi_stage_summary_totals_the_stage_budgets(self) -> None:
        stages = (
            stage_runner.Stage("gate", "scripts.review", typical=10, high=20),
            stage_runner.Stage("suite", "scripts.tests.run", typical=20, high=40),
        )
        results = [stage_runner.Result("gate", "ok", 12.0), stage_runner.Result("suite", "ok", 30.0)]
        with contextlib.redirect_stdout(io.StringIO()) as output:
            stage_runner._summary(results, stages)
        text = output.getvalue()
        self.assertIn("total", text)
        self.assertIn("60 s", text)

    def test_a_finished_run_records_its_stage_verdicts_beside_the_logs(self) -> None:
        import json
        import tempfile
        from pathlib import Path

        stages = (stage_runner.Stage("gate", "scripts.review", typical=55, high=80),)
        results = [stage_runner.Result("gate", "ok", 12.5)]
        with tempfile.TemporaryDirectory() as folder:
            stage_runner._write_summary(Path(folder), "validate", results, stages)
            payload = json.loads((Path(folder) / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["title"], "validate")
        self.assertEqual(payload["total_seconds"], 12.5)
        self.assertEqual(
            payload["stages"],
            [{"key": "gate", "status": "ok", "seconds": 12.5, "high": 80, "fingerprint": "", "manifest": {}}],
        )

    def test_an_empty_plan_runs_nothing(self) -> None:
        self.assertEqual(stage_runner._run(()), [])

    def test_console_output_replaces_characters_the_active_codepage_lacks(self) -> None:
        class Stream:
            def __init__(self):
                self.options: list[dict[str, object]] = []

            def reconfigure(self, **kwargs: object) -> None:
                self.options.append(kwargs)

        out, err = Stream(), Stream()
        safe_console((out, err))
        self.assertEqual(out.options, [{"errors": "replace"}])
        self.assertEqual(err.options, [{"errors": "replace"}])

    def test_a_stale_stage_names_its_changed_inputs(self) -> None:
        import contextlib
        import io
        import json
        import tempfile
        from pathlib import Path

        stage = stage_runner.Stage(
            "gate", "scripts.review", typical=1, high=2, fingerprint="new", manifest=(("a.py", "1"), ("b.py", "2"))
        )
        previous = {
            "created": "earlier",
            "stages": [
                {
                    "key": "gate",
                    "status": "ok",
                    "fingerprint": "old",
                    "manifest": {"a.py": "1", "b.py": "9", "c.py": "3"},
                }
            ],
        }
        out = io.StringIO()
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as folder:
            prior = Path(folder) / "earlier"
            prior.mkdir()
            (prior / "summary.json").write_text(json.dumps(previous), encoding="utf-8")
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                stage_runner._run(
                    (stage,),
                    title="validate",
                    log_root=Path(folder),
                    run_stage=lambda *_args: stage_runner.Result("gate", "ok", 0.1),
                )
        text = out.getvalue() + err.getvalue()
        self.assertIn("[STALE] gate: changed inputs: b.py, c.py", text)

    def test_the_one_stage_cli_keeps_child_arguments(self) -> None:
        stage = stage_runner._stage_from_argv(["pkg.module", "--update", "--stage-known", "gate"])
        self.assertEqual(stage.key, "gate")
        self.assertEqual(stage.module, "pkg.module")
        self.assertEqual(stage.typical, 55)
        self.assertEqual(stage.high, 80)
        self.assertEqual(stage.arguments, ("--update",))

    def test_the_one_stage_cli_accepts_explicit_bounds_and_title(self) -> None:
        stage = stage_runner._stage_from_argv(
            ["pkg.module", "--stage-title", "build", "--stage-typical", "90", "--stage-high", "600", "--check"]
        )
        self.assertEqual((stage.key, stage.typical, stage.high, stage.arguments), ("build", 90.0, 600.0, ("--check",)))

    def test_the_one_stage_cli_needs_a_module(self) -> None:
        with self.assertRaises(SystemExit):
            stage_runner._stage_from_argv([])
