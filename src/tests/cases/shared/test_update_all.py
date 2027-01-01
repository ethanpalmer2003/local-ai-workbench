"""The full-update ordering, selection and failure report."""

import contextlib
import io
import unittest
from types import SimpleNamespace

from src.download import update_all


class UpdateAllTests(unittest.TestCase):
    def test_steps_run_quick_then_models_then_long_work(self):
        self.assertEqual(
            [step.key for step in update_all.STEPS], ["frameworks", "models", "environment", "corpora", "builds"]
        )
        self.assertEqual(update_all.LONG_KEYS, ("environment", "corpora", "builds"))

    def test_each_step_is_its_own_module_process(self):
        commands = [update_all.command(step, executable="python") for step in update_all.STEPS]
        self.assertEqual(commands[0], ["python", "-m", "src.download.frameworks.update_frameworks", "--yes"])
        self.assertEqual(commands[1], ["python", "-m", "src.download.models.update_models", "--yes"])
        self.assertEqual(commands[2], ["python", "-m", "src.tools.maintenance.sync_python_env"])
        self.assertEqual(commands[3], ["python", "-m", "src.download.benchmarks", "--download", "--yes"])
        self.assertEqual(commands[4], ["python", "-m", "src.download.frameworks.build_frameworks", "--build", "--yes"])

    def test_update_prerequisites_flag_is_added_to_the_framework_step(self):
        commands = update_all.command(update_all.STEPS[0], executable="python", update_prerequisites=True)
        self.assertEqual(
            commands, ["python", "-m", "src.download.frameworks.update_frameworks", "--yes", "--update-prerequisites"]
        )
        self.assertEqual(
            update_all.command(update_all.STEPS[1], executable="python", update_prerequisites=True),
            ["python", "-m", "src.download.models.update_models", "--yes"],
        )

    def test_dry_run_prints_the_plan_and_starts_nothing(self):
        calls = []
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = update_all.main(["--dry-run", "--long-only"], runner=lambda *_args, **_kwargs: calls.append(True))
        self.assertEqual(code, 0)
        self.assertEqual(calls, [])
        self.assertIn("environment", output.getvalue())
        self.assertIn("builds", output.getvalue())
        self.assertNotIn("| frameworks", output.getvalue())

    def test_only_keeps_step_order_and_skips_the_rest(self):
        calls = []
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = update_all.main(
                ["--yes", "--only", "corpora", "frameworks"],
                runner=lambda command, **_kwargs: calls.append(command) or SimpleNamespace(returncode=0),
            )
        self.assertEqual(code, 0)
        self.assertEqual(
            [command[2] for command in calls], ["src.download.frameworks.update_frameworks", "src.download.benchmarks"]
        )

    def test_a_failed_step_is_reported_and_later_steps_still_run(self):
        calls = []

        def run(command, **_kwargs):
            calls.append(command)
            return SimpleNamespace(returncode=1 if len(calls) == 1 else 0)

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = update_all.main(["--yes"], runner=run)
        self.assertEqual(code, 1)
        self.assertEqual(len(calls), len(update_all.STEPS))
        self.assertIn("frameworks", output.getvalue())
        self.assertIn("failed", output.getvalue())
