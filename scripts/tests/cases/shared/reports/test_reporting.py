import csv
import json
import unittest
from pathlib import Path

from scripts.benchmarks.shared import reporting
from scripts.benchmarks.shared.reporting import report_run
from scripts.shared.timing import timed
from scripts.tests.shared.paths import CasePaths, Outcome, RunPaths


class RangeFindings(unittest.TestCase):
    def test_only_out_of_range_values_are_findings(self):
        ranges = {"decode_tok_s[a]": (40.0, 300.0), "decode_tok_s[b]": (40.0, 300.0)}
        self.assertEqual(
            reporting._range_findings({"decode_tok_s[a]": 5.0, "decode_tok_s[b]": 114.4}, ranges),
            ["decode_tok_s[a]=5.0 outside expected [40.0, 300.0]"],
        )

    def test_a_missing_value_is_not_a_finding(self):
        self.assertEqual(reporting._range_findings({}, {"decode_tok_s": (40.0, 300.0)}), [])


class Reporting(unittest.TestCase):
    def test_report_categories_are_lowercase_hyphenated_slugs(self):
        self.assertEqual(reporting.RunReport("fixture", "model-free").category, "model-free")
        with self.assertRaisesRegex(ValueError, "lowercase hyphenated slug"):
            reporting.RunReport("fixture", "bad_category")

    def test_partial_results_preserve_settings_and_flat_csv(self):
        with CasePaths(__file__).temporary_directory() as folder:
            output = RunPaths(Path(folder))
            output.create()
            with (
                self.assertRaisesRegex(RuntimeError, "second clip failed"),
                report_run(output, "fixture", "model-free", settings={"repeat": 2}) as report,
            ):
                report.results.append({"seconds": 12.5, "settings": {"tile": 64}, "outputs": ["clip.mp4"]})
                raise RuntimeError("second clip failed")
            payload = json.loads((output.artifacts / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["settings"], {"repeat": 2})
            self.assertEqual(payload["status"], "failed")
            self.assertEqual(payload["error"], "second clip failed")
            self.assertEqual(len(payload["results"]), 1)
            with (output.artifacts / "results.csv").open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(rows[0]["settings.tile"], "64")
            self.assertEqual(json.loads(rows[0]["outputs"]), ["clip.mp4"])

    def test_run_layout_groups_outcome_and_preserves_internal_folders(self):
        """a run sits under its date, so a day of evidence is one folder."""
        with CasePaths(__file__).temporary_directory() as folder:
            default = CasePaths(__file__).new_run(output_root=Path(folder))
            reviewed = CasePaths(__file__).new_run(Outcome.NO_GAIN, output_root=Path(folder))
            self.assertEqual(default.root.parent.parent.name, "unreviewed")
            self.assertRegex(default.root.parent.name, r"^\d{4}-\d{2}-\d{2}$")
            self.assertEqual(reviewed.root.parent.parent.name, "no-gain")
            self.assertTrue(all(path.is_dir() for path in (reviewed.logs, reviewed.artifacts, reviewed.temp)))

    def test_failed_and_completed_runs_write_matching_reports(self):
        with CasePaths(__file__).temporary_directory() as folder:
            output = RunPaths(Path(folder))
            output.create()
            with self.assertRaisesRegex(RuntimeError, "fixture"), report_run(output, "fixture", "model-free"):
                raise RuntimeError("fixture")
            payload = json.loads((output.artifacts / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["status"], "failed")
            self.assertGreaterEqual(payload["total_seconds"], 0)
            self.assertIn("Status: failed", (output.artifacts / "report.md").read_text(encoding="utf-8"))
            with report_run(output, "fixture", "model-free", reasoning="medium"):
                pass
            self.assertEqual(json.loads((output.artifacts / "report.json").read_text())["reasoning"], "medium")
            self.assertIn("Reasoning: medium", (output.artifacts / "report.md").read_text(encoding="utf-8"))
            self.assertEqual(json.loads((output.artifacts / "report.json").read_text())["status"], "completed")

    def test_interruption_is_preserved_and_propagated(self):
        with CasePaths(__file__).temporary_directory() as folder:
            output = RunPaths(Path(folder))
            output.create()
            with self.assertRaises(KeyboardInterrupt), report_run(output, "fixture", "model-free"):
                raise KeyboardInterrupt
            payload = json.loads((output.artifacts / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["status"], "interrupted")

    def test_successful_cli_exit_is_not_a_failure(self):
        with CasePaths(__file__).temporary_directory() as folder:
            output = RunPaths(Path(folder))
            output.create()
            with self.assertRaises(SystemExit), report_run(output, "fixture", "model-free"):
                raise SystemExit(0)
            payload = json.loads((output.artifacts / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["status"], "completed")

    def test_a_report_without_a_recorded_identity_stays_unprovenanced(self):
        with CasePaths(__file__).temporary_directory() as folder:
            output = RunPaths(Path(folder))
            output.create()
            with report_run(output, "fixture", "model-free"):
                pass
            payload = json.loads((output.artifacts / "report.json").read_text(encoding="utf-8"))
            self.assertNotIn("provenance", payload)

    def test_a_recorded_identity_reaches_the_report(self):
        workspace: reporting.provenance.WorkspaceState = {"path": "workspace", "commit": None, "dirty": None}
        with CasePaths(__file__).temporary_directory() as folder:
            output = RunPaths(Path(folder))
            output.create()
            with report_run(output, "fixture", "model-free") as report:
                report.record_provenance(models=[], frameworks=[], workspace=workspace)
            payload = json.loads((output.artifacts / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["provenance"]["subject"], "fixture")
            self.assertEqual(payload["provenance"]["workspace"]["path"], "workspace")

    def test_recorded_inputs_name_the_frameworks_and_files_a_run_used(self):
        frameworks: reporting.provenance.FrameworkState = {
            "key": "llamacpp",
            "dir": "",
            "commit": None,
            "dirty": None,
            "binaries": {},
        }
        workspace: reporting.provenance.WorkspaceState = {"path": "workspace", "commit": None, "dirty": None}
        with CasePaths(__file__).temporary_directory() as folder:
            weight = Path(folder) / "weights.gguf"
            weight.write_bytes(b"weights")
            output = RunPaths(Path(folder) / "run")
            output.create()
            with report_run(output, "fixture", "model-free") as report:
                reporting.record_inputs(
                    report,
                    frameworks=("llamacpp",),
                    models={"chat": weight},
                    framework_lookup=lambda _key: frameworks,
                    workspace=workspace,
                )
            payload = json.loads((output.artifacts / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["provenance"]["frameworks"], [frameworks])
            self.assertEqual(payload["provenance"]["models"][0]["label"], "chat")
            self.assertTrue(payload["provenance"]["models"][0]["present"])


if __name__ == "__main__":
    with timed("shared/test_reporting"):
        unittest.main()
