"""The gate's entry point: a clean tree short-circuits unless a flag asked for every section."""

import contextlib
import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts.review import __main__ as gate
from scripts.tools import push_schedule


class GateEntryTests(unittest.TestCase):
    def test_a_clean_tree_checks_nothing(self):
        with (
            patch.object(gate, "changed_since_upstream", return_value=[]),
            patch.object(gate, "full_gate") as full,
            patch.object(gate, "touched_gate") as touched,
        ):
            self.assertEqual(gate.main([]), 0)
        full.assert_not_called()
        touched.assert_not_called()

    def test_a_clean_tree_still_runs_every_section_when_all_was_asked_for(self):
        with (
            patch.object(gate, "changed_since_upstream", return_value=[]),
            patch.object(gate, "full_gate", return_value=0) as full,
        ):
            self.assertEqual(gate.main(["--all"]), 0)
        full.assert_called_once()

    def test_an_unpushed_change_scopes_the_gate_to_it(self):
        with (
            patch.object(gate, "changed_since_upstream", return_value=["scripts/shared/io/changes.py"]),
            patch.object(gate, "touched_gate", return_value=0) as touched,
            patch.object(gate, "full_gate") as full,
        ):
            self.assertEqual(gate.main([]), 0)
        touched.assert_called_once()
        full.assert_not_called()

    def test_a_normal_pre_push_skips_the_gate(self):
        with (
            patch.object(gate.push_schedule, "hook_due", return_value=False) as due,
            patch.object(gate, "changed_since_upstream") as changed,
            patch.object(gate, "full_gate") as full,
            patch.object(gate, "touched_gate") as touched,
        ):
            self.assertEqual(gate.main(["--push"]), 0)
        due.assert_called_once_with("full review gate")
        changed.assert_not_called()
        full.assert_not_called()
        touched.assert_not_called()

    def test_a_due_pre_push_runs_the_whole_gate_without_reading_changes(self):
        with (
            patch.object(gate.push_schedule, "hook_due", return_value=True) as due,
            patch.object(gate, "changed_since_upstream") as changed,
            patch.object(gate, "full_gate", return_value=0) as full,
            patch.object(gate, "touched_gate") as touched,
        ):
            self.assertEqual(gate.main(["--push"]), 0)
        due.assert_called_once_with("full review gate")
        full.assert_called_once_with([], pushing=True, changed=None)
        changed.assert_not_called()
        touched.assert_not_called()


class PushScheduleTests(unittest.TestCase):
    def test_the_first_push_starts_the_window_and_same_head_counts_once(self):
        with (
            TemporaryDirectory() as folder,
            patch.object(push_schedule, "state_path", return_value=Path(folder) / "full-run.json"),
            patch.object(push_schedule, "_head", return_value="h1"),
        ):
            first = push_schedule.begin_push(now=1000.0)
            second = push_schedule.begin_push(now=1001.0)
        self.assertFalse(first.due)
        self.assertEqual((first.pushes, first.last_full_at, first.head), (1, None, "h1"))
        self.assertEqual(second, first)

    def test_the_twentieth_push_is_due_and_a_passed_full_run_resets(self):
        with TemporaryDirectory() as folder:
            stamp = Path(folder) / "full-run.json"
            results = []
            for index in range(20):
                with (
                    patch.object(push_schedule, "state_path", return_value=stamp),
                    patch.object(push_schedule, "_head", return_value=f"h{index}"),
                ):
                    results.append(push_schedule.begin_push(now=1000.0 + index))
            self.assertTrue(all(not item.due for item in results[:19]))
            self.assertEqual(results[18].pushes, 19)
            self.assertTrue(results[19].due)
            self.assertEqual(results[19].pushes, 20)
            with patch.object(push_schedule, "state_path", return_value=stamp):
                push_schedule.complete_full_run(now=2000.0)
                with patch.object(push_schedule, "_head", return_value="next"):
                    reset = push_schedule.begin_push(now=2001.0)
            self.assertFalse(reset.due)
            self.assertEqual(reset.pushes, 1)
            self.assertEqual(reset.last_full_at, 2000.0)

    def test_the_next_push_after_24h_is_due_even_with_few_pushes(self):
        with TemporaryDirectory() as folder:
            stamp = Path(folder) / "full-run.json"
            with (
                patch.object(push_schedule, "state_path", return_value=stamp),
                patch.object(push_schedule, "_head", return_value="h0"),
            ):
                push_schedule.begin_push(now=0.0)
                push_schedule.complete_full_run(now=0.0)
            with (
                patch.object(push_schedule, "state_path", return_value=stamp),
                patch.object(push_schedule, "_head", return_value="h1"),
            ):
                early = push_schedule.begin_push(now=23 * 3600)
            with (
                patch.object(push_schedule, "state_path", return_value=stamp),
                patch.object(push_schedule, "_head", return_value="h2"),
            ):
                late = push_schedule.begin_push(now=24 * 3600)
        self.assertFalse(early.due)
        self.assertTrue(late.due)
        self.assertEqual(late.pushes, 2)

    def test_hook_due_reports_the_schedule_decision(self):
        skipped = push_schedule.PushSchedule(False, 4, 0.0, "h")
        due = push_schedule.PushSchedule(True, 20, 0.0, "h")
        with (
            patch.object(push_schedule, "begin_push", return_value=skipped),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertFalse(push_schedule.hook_due("full review gate", now=3600.0))
        self.assertIn("skipped until the periodic full run", output.getvalue())
        with (
            patch.object(push_schedule, "begin_push", return_value=due),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertTrue(push_schedule.hook_due("full review gate", now=3600.0))
        self.assertIn("due at push 20/20", output.getvalue())


if __name__ == "__main__":
    unittest.main()
