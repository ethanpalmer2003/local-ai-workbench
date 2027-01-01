"""A short run never asks. A run expected to pass five minutes asks, and refuses when nobody can answer."""

import contextlib
import io
import sys
import unittest
from unittest.mock import Mock, patch

from src.shared import consent
from src.shared.platform import terminal


class ConsentTests(unittest.TestCase):
    def test_a_short_run_never_asks(self):
        with patch("src.shared.consent.sys.stdin", Mock(isatty=lambda: False)):
            self.assertTrue(consent.ask("Review gate", 55))

    def test_a_long_unattended_run_refuses_and_says_why(self):
        printed = io.StringIO()
        with patch("src.shared.consent.sys.stdin", Mock(isatty=lambda: False)), contextlib.redirect_stdout(printed):
            self.assertFalse(consent.ask("Full validation", 600))
        self.assertIn("--yes", printed.getvalue())

    def test_yes_starts_a_long_run_without_a_terminal(self):
        with patch("src.shared.consent.sys.stdin", Mock(isatty=lambda: False)):
            self.assertTrue(consent.ask("Full validation", 600, True))

    def test_environment_reports_consent_without_arguments(self):
        with patch.dict(consent.os.environ, {consent.CONSENT_ENV: "1"}):
            self.assertTrue(consent._environment_given())
        with patch.dict(consent.os.environ, {}, clear=True):
            self.assertFalse(consent._environment_given())

    def test_an_always_run_asks_below_the_duration_bound(self):
        printed = io.StringIO()
        with patch("src.shared.consent.sys.stdin", Mock(isatty=lambda: False)), contextlib.redirect_stdout(printed):
            self.assertFalse(consent.ask("Full model-free suite", 80, always=True))
        self.assertIn("--yes or set AI_CONSENT=1", printed.getvalue())

    def test_the_person_at_the_terminal_answers(self):
        cases = (("yes\n", True), (" YES \n", True), ("no\n", False), ("", False))
        for answer, expected in cases:
            with (
                patch("src.shared.consent.sys.stdin", Mock(isatty=lambda: True, readline=lambda answer=answer: answer)),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(consent.ask("Full validation", 600), expected, answer)

    def test_the_prompt_says_it_is_waiting_and_confirms_the_answer(self):
        printed = io.StringIO()
        with (
            patch("src.shared.consent.sys.stdin", Mock(isatty=lambda: True, readline=lambda: "yes\n")),
            contextlib.redirect_stdout(printed),
        ):
            self.assertTrue(consent.ask("Framework update", 600))
        text = printed.getvalue()
        self.assertIn("Type yes to continue:", text)
        self.assertIn("[WAIT] nothing runs until you type yes", text)
        self.assertIn("[OK] confirmed", text)

    def test_the_boundary_is_five_minutes(self):
        self.assertFalse(consent._is_long(consent.LONG_RUN_SECONDS - 1))
        self.assertTrue(consent._is_long(consent.LONG_RUN_SECONDS))

    def test_terminal_request_reads_flag_or_environment(self):
        self.assertTrue(terminal._requested([terminal.FLAG]))
        with patch.dict(terminal.os.environ, {terminal.ENV_VAR: "1"}):
            self.assertTrue(terminal._requested([]))
        with patch.dict(terminal.os.environ, {}, clear=True):
            self.assertFalse(terminal._requested([]))

    def test_terminal_default_and_opt_out(self):
        with patch.dict(terminal.os.environ, {}, clear=True):
            self.assertTrue(terminal._requested([], default=True))
            self.assertFalse(terminal._requested([terminal.NO_FLAG], default=True))
            self.assertTrue(terminal._requested([terminal.FLAG], default=False))
        with patch.dict(terminal.os.environ, {terminal.ENV_VAR: "0"}, clear=True):
            self.assertFalse(terminal._requested([], default=True))
        with patch.dict(terminal.os.environ, {terminal.ENV_VAR: "1"}, clear=True):
            self.assertTrue(terminal._requested([], default=False))

    def test_consent_flag_accepts_no_terminal(self):
        import argparse

        parser = argparse.ArgumentParser()
        consent.flag(parser)
        self.assertTrue(parser.parse_args([terminal.NO_FLAG]).no_terminal)

    def test_take_splits_the_flag_and_forward_puts_it_back(self):
        self.assertEqual(consent.take(["--yes", "--download"]), (True, ["--download"]))
        self.assertEqual(consent.take(["--download"]), (False, ["--download"]))
        self.assertEqual(consent.forward(True, ["--download"]), ["--yes", "--download"])
        self.assertEqual(consent.forward(False, ["--download"]), ["--download"])

    def test_confirm_asks_even_for_a_fast_irreversible_action(self):
        with (
            patch("src.shared.consent.sys.stdin", Mock(isatty=lambda: False)),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertFalse(consent.confirm("Stop every checkout-owned service"))
        with patch("src.shared.consent.sys.stdin", Mock(isatty=lambda: False)):
            self.assertTrue(consent.confirm("Stop every checkout-owned service", given=True))

    def test_require_refuses_an_unattended_entry_point(self):
        original = sys.argv
        sys.argv = ["benchmark"]
        try:
            with (
                patch("src.shared.consent.sys.stdin", Mock(isatty=lambda: False)),
                contextlib.redirect_stdout(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                consent.require(900)
        finally:
            sys.argv = original

    def test_require_accepts_yes_anywhere_and_keeps_help_free(self):
        original = sys.argv
        try:
            sys.argv = ["benchmark", "--yes", "--repeats", "1"]
            consent.require(900)
            self.assertEqual(sys.argv[1:], ["--repeats", "1"])
        finally:
            sys.argv = original

        class _UnusedStdin:
            def isatty(self) -> bool:
                raise AssertionError("--help must not inspect the terminal")

        try:
            sys.argv = ["benchmark", "--help"]
            with patch("src.shared.consent.sys.stdin", _UnusedStdin()):
                consent.require(900)
        finally:
            sys.argv = original
