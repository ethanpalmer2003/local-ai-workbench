"""The duplicate block report scans Python, JavaScript and HTML."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from scripts.review.registries import jscpd_report


class JscpdReportTests(unittest.TestCase):
    def test_report_formats_include_python_javascript_and_html(self):
        self.assertEqual(jscpd_report.FORMATS, ("python", "javascript", "markup"))
        self.assertEqual(jscpd_report.MIN_TOKENS, 60)

    def test_main_requests_every_configured_format(self):
        data = {"statistics": {"total": {"clones": 0, "percentage": 0}}, "duplicates": []}
        with mock.patch.object(jscpd_report, "run_jscpd", return_value=data) as run, redirect_stdout(io.StringIO()):
            status = jscpd_report.main([])
        self.assertEqual(status, 0)
        run.assert_called_once_with(
            jscpd_report.TARGETS, jscpd_report.IGNORE, jscpd_report.OUTPUT_DIR, formats=jscpd_report.FORMATS
        )

    def test_run_jscpd_passes_comma_separated_formats(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            executable = output / "jscpd"
            executable.write_text("", encoding="utf-8")

            def fake_run(command, **_kwargs):
                report = output / "jscpd-report.json"
                report.write_text(json.dumps({"duplicates": []}), encoding="utf-8")
                return mock.Mock(returncode=0, stdout="", stderr="")

            with (
                mock.patch.object(jscpd_report, "EXE", executable),
                mock.patch.object(jscpd_report.subprocess, "run", side_effect=fake_run) as run,
            ):
                result = jscpd_report.run_jscpd(
                    jscpd_report.TARGETS, jscpd_report.IGNORE, output, formats=jscpd_report.FORMATS
                )
        self.assertEqual(result, {"duplicates": []})
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("--format") + 1], "python,javascript,markup")


if __name__ == "__main__":
    unittest.main()
