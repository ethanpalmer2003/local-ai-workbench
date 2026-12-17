"""Low integrity label check and repair. The ACL calls are mocked, nothing is changed."""

import tempfile
import unittest
from pathlib import Path

from scripts.review.audit.windows import low_integrity


def icacls_output(text: str):
    from subprocess import CompletedProcess

    return CompletedProcess(["icacls"], 0, stdout=text, stderr="")


class LowIntegrityTests(unittest.TestCase):
    def test_a_low_label_line_is_detected(self):
        output = icacls_output("path Mandatory Label\\Low Mandatory Level:(OI)(CI)(NW)\n")
        self.assertTrue(low_integrity._is_low(low_integrity._label(Path("path"), run=lambda *_args, **_kwargs: output)))

    def test_medium_is_not_reported_as_low(self):
        output = icacls_output("path Mandatory Label\\Medium Mandatory Level:(NW)\n")
        self.assertFalse(
            low_integrity._is_low(low_integrity._label(Path("path"), run=lambda *_args, **_kwargs: output))
        )

    def test_fix_sets_medium_on_the_root_and_existing_subtrees(self):
        commands: list[list[str]] = []

        def run(command: list[str], **_kwargs: object):
            commands.append(command)
            return icacls_output("")

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "bat").mkdir()
            self.assertEqual(low_integrity._fix(base=root, run=run), 0)
        self.assertTrue(any("(OI)(CI)Medium" in " ".join(command) for command in commands))
        self.assertTrue(any("/T" in command for command in commands))

    def test_a_refused_fix_reports_the_failure(self):
        from subprocess import CompletedProcess

        refused = CompletedProcess(["icacls"], 5, stdout="", stderr="Access is denied.\n")
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(low_integrity._fix(base=Path(folder), run=lambda *_args, **_kwargs: refused), 1)


if __name__ == "__main__":
    unittest.main()
