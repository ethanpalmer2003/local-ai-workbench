"""Full validation runner: the stage plan, the framework preflight and the dry run."""

import contextlib
import io
import unittest
from unittest.mock import patch

from scripts.config.shared import stage_times
from scripts.tests import validate

DEFAULT = ["frameworks", "gate", "suite", "launchers", "backends"]


class ValidatePlanTests(unittest.TestCase):
    def test_every_stage_has_a_low_typical_and_high_range(self) -> None:
        for stage in validate.plan():
            low, typical, high = stage_times.RANGES[stage.key]
            self.assertLess(low, typical)
            self.assertLess(typical, high)

    def test_frameworks_update_runs_before_the_checks(self) -> None:
        self.assertEqual([stage.key for stage in validate.plan()], DEFAULT)
        self.assertEqual(validate.plan()[0].module, "scripts.download.frameworks.update_frameworks")
        self.assertIn("--skip-comfyui", validate.plan()[0].arguments)

    def test_the_model_check_is_opt_in(self) -> None:
        self.assertNotIn("models", [stage.key for stage in validate.plan()])
        keys = [stage.key for stage in validate.plan(models=True)]
        self.assertEqual(keys, ["frameworks", "models", "gate", "suite", "launchers", "backends"])

    def test_update_stages_keep_their_own_output(self) -> None:
        stages = {stage.key: stage for stage in validate.plan(models=True)}
        self.assertTrue(stages["frameworks"].stream)
        self.assertTrue(stages["models"].stream)
        self.assertFalse(stages["gate"].stream)

    def test_plan_narrows_by_key(self) -> None:
        self.assertEqual([stage.key for stage in validate.plan(["suite"])], ["suite"])
        self.assertEqual(len(validate.plan(DEFAULT)), len(DEFAULT))

    def test_dry_run_prints_the_plan_and_spawns_nothing(self) -> None:
        launched: list[bool] = []
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(
                validate.main(["--dry-run", "--models"], runner=lambda *_args, **_kwargs: launched.append(True) or []),
                0,
            )
        self.assertEqual(launched, [])
        self.assertIn("frameworks", output.getvalue())
        self.assertIn("models", output.getvalue())
        self.assertIn("backends", output.getvalue())

    def test_a_parked_build_gets_its_own_stage(self) -> None:
        stages = {stage.key: stage for stage in validate.plan(build="rdna")}
        self.assertEqual(stages["build"].module, "scripts.download.frameworks.build_frameworks")
        self.assertEqual(stages["build"].arguments, ("--build", "--only", "rdna", "--yes"))
        self.assertNotIn("--build", stages["frameworks"].arguments)
        self.assertNotIn("--build", stages["gate"].arguments)

    def test_no_update_drops_the_framework_preflight(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(validate.main(["--dry-run", "--no-update"]), 0)
        self.assertNotIn("\n  frameworks", output.getvalue())

    def test_a_real_run_enables_the_model_and_install_checks(self) -> None:
        ran: list[bool] = []
        with patch.dict(validate.os.environ, {}, clear=False):
            validate.os.environ.pop("AI_MODEL_CHECKS", None)
            self.assertEqual(
                validate.main(
                    ["--only", "suite"],
                    runner=lambda *_args, **_kwargs: ran.append(True) or [],
                    confirm=lambda *_args: True,
                ),
                0,
            )
            self.assertEqual(validate.os.environ["AI_MODEL_CHECKS"], "1")
        self.assertEqual(ran, [True])
