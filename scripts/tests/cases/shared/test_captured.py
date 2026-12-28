"""Expected subprocess warnings stay out of captured failure output."""

import contextlib
import io
import subprocess
import unittest

from scripts.shared.io.captured import print_on_failure, visible_lines

CRLF = "warning: in the working copy of 'scripts/x.py', CRLF will be replaced by LF the next time Git touches it"


class CapturedOutputTests(unittest.TestCase):
    def test_expected_warnings_are_filtered(self):
        self.assertEqual(visible_lines(f"{CRLF}\nreal line\n"), ["real line"])

    def test_success_prints_nothing_and_failure_prints_filtered_lines(self):
        done = subprocess.CompletedProcess([], 0, stdout="ok\n", stderr=CRLF)
        failed = subprocess.CompletedProcess([], 1, stdout="out\n", stderr=f"{CRLF}\nerr\n")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            print_on_failure(done)
            print_on_failure(failed)
        self.assertEqual(output.getvalue(), "out\nerr\n")
