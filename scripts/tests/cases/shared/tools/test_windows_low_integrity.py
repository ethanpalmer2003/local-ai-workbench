"""Low integrity label check and repair. The ACL calls are mocked, nothing is changed."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.config import project_config as project_cfg
from scripts.review.audit import windows_low_integrity


def icacls_output(text: str):
    from subprocess import CompletedProcess

    return CompletedProcess(["icacls"], 0, stdout=text, stderr="")


class LowIntegrityTests(unittest.TestCase):
    def test_a_low_label_line_is_detected(self):
        output = icacls_output("path Mandatory Label\\Low Mandatory Level:(OI)(CI)(NW)\n")
        with patch.object(windows_low_integrity.subprocess, "run", return_value=output):
            self.assertTrue(windows_low_integrity._is_low(windows_low_integrity._label(Path("path"))))

    def test_medium_is_not_reported_as_low(self):
        output = icacls_output("path Mandatory Label\\Medium Mandatory Level:(NW)\n")
        with patch.object(windows_low_integrity.subprocess, "run", return_value=output):
            self.assertFalse(windows_low_integrity._is_low(windows_low_integrity._label(Path("path"))))

    def test_fix_sets_medium_on_the_root_and_existing_subtrees(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "bat").mkdir()
            with (
                patch.object(project_cfg, "BASE_DIR", root),
                patch.object(windows_low_integrity.subprocess, "run", return_value=icacls_output("")) as run,
            ):
                self.assertEqual(windows_low_integrity._fix(), 0)
        commands = [call.args[0] for call in run.call_args_list]
        self.assertTrue(any("(OI)(CI)Medium" in " ".join(command) for command in commands))
        self.assertTrue(any("/T" in command for command in commands))

    def test_a_refused_fix_reports_the_failure(self):
        from subprocess import CompletedProcess

        refused = CompletedProcess(["icacls"], 5, stdout="", stderr="Access is denied.\n")
        with patch.object(windows_low_integrity.subprocess, "run", return_value=refused):
            self.assertEqual(windows_low_integrity._fix(), 1)


if __name__ == "__main__":
    unittest.main()
