"""The gate's entry point: a clean tree short-circuits unless a flag asked for every section."""

import contextlib
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from src.review import __main__ as gate
from src.tools import push_schedule


def _burst_pushes(stamp: Path, prefix: str) -> list[push_schedule.PushSchedule]:
    """One full window of pushes at one-second spacing, inside the minimum interval."""
    return [
        push_schedule._begin_push(now=100.0 + index, state_file=stamp, head=f"{prefix}{index}")
        for index in range(push_schedule.FULL_RUN_PUSHES)
    ]


class GateEntryTests(unittest.TestCase):
    def test_a_clean_tree_checks_nothing(self):
        calls: list[str] = []
        seams = gate.EntrySeams(
            changed=lambda: [],
            full=lambda *_args, **_kwargs: calls.append("full") or 0,
            touched=lambda *_args, **_kwargs: calls.append("touched") or 0,
        )
        self.assertEqual(gate.main([], seams=seams), 0)
        self.assertEqual(calls, [])

    def test_a_clean_tree_still_runs_every_section_when_all_was_asked_for(self):
        calls: list[str] = []
        seams = gate.EntrySeams(changed=lambda: [], full=lambda *_args, **_kwargs: calls.append("full") or 0)
        self.assertEqual(gate.main(["--all"], seams=seams), 0)
        self.assertEqual(calls, ["full"])

    def test_an_unpushed_change_scopes_the_gate_to_it(self):
        calls: list[str] = []
        seams = gate.EntrySeams(
            changed=lambda: ["src/shared/io/changes.py"],
            touched=lambda *_args, **_kwargs: calls.append("touched") or 0,
            full=lambda *_args, **_kwargs: calls.append("full") or 0,
        )
        self.assertEqual(gate.main([], seams=seams), 0)
        self.assertEqual(calls, ["touched"])

    def test_a_normal_pre_push_runs_the_scoped_gate(self):
        calls: list[str] = []
        due_labels: list[str] = []
        seams = gate.EntrySeams(
            hook_due=lambda label, *_args, **_kwargs: due_labels.append(label) or False,
            gate_retry=lambda: frozenset(),
            complete_retry=lambda: None,
            changed=lambda: ["src/shared/io/changes.py"],
            committed=lambda _changed: set(),
            full=lambda *_args, **_kwargs: calls.append("full") or 0,
            touched=lambda *_args, **_kwargs: calls.append("touched") or 0,
        )
        self.assertEqual(gate.main(["--push"], seams=seams), 0)
        self.assertEqual(due_labels, ["full review gate"])
        self.assertEqual(calls, ["touched"])

    def test_a_failed_full_gate_rerun_is_scoped_to_recorded_sections(self):
        calls: list[object] = []
        seams = gate.EntrySeams(
            hook_due=lambda label, *_args, **_kwargs: label == "full review gate",
            gate_retry=lambda: frozenset({"visibility", "inventory"}),
            complete_retry=lambda: calls.append("complete") or None,
            full=lambda *_args, **kwargs: calls.append(kwargs.get("only_sections")) or 0,
            changed=lambda: [],
        )
        self.assertEqual(gate.main(["--push"], seams=seams), 0)
        self.assertEqual(calls, [frozenset({"visibility", "inventory"}), "complete"])

    def test_a_due_pre_push_runs_the_whole_gate_without_reading_changes(self):
        calls: list[str] = []
        due_labels: list[str] = []
        full_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

        def full(*args: Any, **kwargs: Any) -> int:
            calls.append("full")
            full_calls.append((args, kwargs))
            return 0

        seams = gate.EntrySeams(
            hook_due=lambda label, *_args, **_kwargs: due_labels.append(label) or True,
            gate_retry=lambda: frozenset(),
            complete_retry=lambda: None,
            last_full_commit=lambda: None,
            changed=lambda: calls.append("changed") or [],
            full=full,
            touched=lambda *_args, **_kwargs: calls.append("touched") or 0,
        )
        self.assertEqual(gate.main(["--push"], seams=seams), 0)
        self.assertEqual(due_labels, ["full review gate"])
        self.assertEqual(calls, ["full"])
        self.assertEqual(full_calls, [(([],), {"pushing": True, "changed": None})])


class PushScheduleTests(unittest.TestCase):
    def test_the_first_push_starts_the_window_and_same_head_counts_once(self):
        with TemporaryDirectory() as folder:
            stamp = Path(folder) / "full-run.json"
            first = push_schedule._begin_push(now=1000.0, state_file=stamp, head="h1")
            second = push_schedule._begin_push(now=1001.0, state_file=stamp, head="h1")
        self.assertFalse(first.due)
        self.assertEqual((first.pushes, first.last_full_at, first.head), (1, None, "h1"))
        self.assertEqual(second, first)

    def test_the_configured_push_limit_is_due_and_a_passed_full_run_resets(self):
        limit = push_schedule.FULL_RUN_PUSHES
        with TemporaryDirectory() as folder:
            stamp = Path(folder) / "full-run.json"
            results = []
            for index in range(limit):
                results.append(push_schedule._begin_push(now=1000.0 + index, state_file=stamp, head=f"h{index}"))
            self.assertTrue(all(not item.due for item in results[: limit - 1]))
            self.assertEqual(results[limit - 2].pushes, limit - 1)
            self.assertTrue(results[limit - 1].due)
            self.assertEqual(results[limit - 1].pushes, limit)
            push_schedule._complete_full_run(now=2000.0, state_file=stamp)
            self.assertEqual(push_schedule.last_full_commit(state_file=stamp), f"h{limit - 1}")
            reset = push_schedule._begin_push(now=2001.0, state_file=stamp, head="next")
            self.assertFalse(reset.due)
            self.assertEqual(reset.pushes, 1)
            self.assertEqual(reset.last_full_at, 2000.0)
            self.assertEqual(reset.last_full_commit, f"h{limit - 1}")

    def test_the_next_push_after_the_time_window_is_due_even_with_few_pushes(self):
        window = push_schedule.FULL_RUN_SECONDS
        with TemporaryDirectory() as folder:
            stamp = Path(folder) / "full-run.json"
            push_schedule._begin_push(now=0.0, state_file=stamp, head="h0")
            push_schedule._complete_full_run(now=0.0, state_file=stamp)
            early = push_schedule._begin_push(now=window - 3600, state_file=stamp, head="h1")
            late = push_schedule._begin_push(now=window, state_file=stamp, head="h2")
        self.assertFalse(early.due)
        self.assertTrue(late.due)
        self.assertEqual(late.pushes, 2)

    def test_a_full_run_cannot_repeat_within_the_minimum_interval(self):
        minimum = push_schedule.FULL_RUN_MIN_SECONDS
        with TemporaryDirectory() as folder:
            stamp = Path(folder) / "full-run.json"
            push_schedule._begin_push(now=0.0, state_file=stamp, head="h0")
            push_schedule._complete_full_run(now=0.0, state_file=stamp)
            results = _burst_pushes(stamp, "b")
            self.assertTrue(all(not item.due for item in results))
            later = push_schedule._begin_push(now=float(minimum), state_file=stamp, head="after")
        self.assertTrue(later.due)

    def test_fast_periodic_window_is_due_inside_the_full_minimum_interval(self):
        limit = push_schedule.FULL_RUN_PUSHES
        with TemporaryDirectory() as folder:
            stamp = Path(folder) / "full-run.json"
            push_schedule._begin_push(now=0.0, state_file=stamp, head="h0")
            push_schedule._complete_full_run(now=0.0, state_file=stamp)
            results = _burst_pushes(stamp, "f")
            self.assertTrue(all(not item.due for item in results))
            self.assertTrue(results[-1].fast_due)
            push_schedule.complete_fast_run(now=200.0, state_file=stamp)
            after = push_schedule._begin_push(now=201.0, state_file=stamp, head="after")
        self.assertFalse(after.fast_due)
        self.assertEqual(after.fast_pushes, 1)
        self.assertEqual(after.pushes, limit + 1)

    def test_a_failed_full_gate_records_retry_sections_through_the_next_head(self):
        with TemporaryDirectory() as folder:
            stamp = Path(folder) / "full-run.json"
            push_schedule._begin_push(now=0.0, state_file=stamp, head="h0")
            push_schedule.record_gate_failure(["visibility", "inventory"], state_file=stamp)
            self.assertEqual(
                push_schedule.gate_retry_sections(state_file=stamp), frozenset({"visibility", "inventory"})
            )
            push_schedule._begin_push(now=1.0, state_file=stamp, head="h1")
            self.assertEqual(
                push_schedule.gate_retry_sections(state_file=stamp), frozenset({"visibility", "inventory"})
            )
            push_schedule.complete_gate_retry(state_file=stamp)
            self.assertEqual(push_schedule.gate_retry_sections(state_file=stamp), frozenset())
            self.assertFalse(push_schedule._begin_push(now=2.0, state_file=stamp, head="h2").due)

    def test_the_window_label_derives_from_the_schedule_constants(self):
        label = push_schedule._window_label()
        self.assertTrue(label.startswith(f"push {push_schedule.FULL_RUN_PUSHES} or "))

    def test_hook_due_reports_the_schedule_decision(self):
        skipped = push_schedule.PushSchedule(False, 4, 0.0, "h")
        due = push_schedule.PushSchedule(True, push_schedule.FULL_RUN_PUSHES, 0.0, "h")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertFalse(push_schedule.hook_due("full review gate", now=3600.0, schedule=skipped))
        self.assertIn("full run not due", output.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertTrue(push_schedule.hook_due("full review gate", now=3600.0, schedule=due))
        self.assertIn(f"due at push {push_schedule.FULL_RUN_PUSHES}/{push_schedule.FULL_RUN_PUSHES}", output.getvalue())

    def test_harness_smoke_runs_once_per_window(self):
        with TemporaryDirectory() as folder:
            state = Path(folder) / "harness-smoke.json"
            pushes = Path(folder) / "full-run.json"
            pushes.write_text(json.dumps({"total_pushes": 5}), encoding="utf-8")
            self.assertTrue(push_schedule.harness_smoke_due(now=1000.0, state_file=state, push_file=pushes))
            push_schedule.record_harness_smoke(now=1000.0, state_file=state, push_file=pushes)
            self.assertFalse(push_schedule.harness_smoke_due(now=1001.0, state_file=state, push_file=pushes))
            pushes.write_text(json.dumps({"total_pushes": 25}), encoding="utf-8")
            self.assertTrue(push_schedule.harness_smoke_due(now=1002.0, state_file=state, push_file=pushes))
            pushes.write_text(json.dumps({"total_pushes": 5}), encoding="utf-8")
            self.assertTrue(
                push_schedule.harness_smoke_due(
                    now=1000.0 + push_schedule.FULL_RUN_SECONDS, state_file=state, push_file=pushes
                )
            )


if __name__ == "__main__":
    unittest.main()
