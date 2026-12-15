"""Gate timings are medians over retained logs. A corrupt file is skipped, not fatal."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.review.registries import gate_times


def _write(folder: Path, name: str, sections: list[tuple[str, float]], total: float, stage: str | None = None) -> None:
    payload: dict[str, object] = {
        "total_seconds": total,
        "work_seconds": total + 1.0,
        "sections": [{"section": section, "seconds": seconds, "status": 0} for section, seconds in sections],
    }
    if stage is not None:
        payload["stage"] = stage
    (folder / name).write_text(json.dumps(payload), encoding="utf-8")


class GateTimesTests(unittest.TestCase):
    def test_medians_cover_sections_and_both_totals(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            _write(root, "a.json", [("lint", 1.0), ("types", 9.0)], 10.0)
            _write(root, "b.json", [("lint", 3.0), ("types", 7.0)], 12.0)
            _write(root, "c.json", [("lint", 2.0)], 5.0)
            rows = {row.section: row for row in gate_times._medians(gate_times._summaries(root))}
        self.assertEqual((rows["lint"].median_seconds, rows["lint"].runs), (2.0, 3))
        self.assertEqual((rows["types"].median_seconds, rows["types"].runs), (8.0, 2))
        self.assertEqual(rows["total_seconds"].median_seconds, 10.0)
        self.assertEqual(rows["work_seconds"].median_seconds, 11.0)

    def test_a_missing_dir_and_a_corrupt_file_yield_what_survives(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "broken.json").write_text("{nope", encoding="utf-8")
            self.assertEqual(gate_times._medians(gate_times._summaries(root / "absent")), [])
            self.assertIn(render_table_header_only(), gate_times._report(root))
            _write(root, "a.json", [("lint", 1.0)], 2.0)
            self.assertEqual(len(gate_times._medians(gate_times._summaries(root))), 3)

    def test_a_stage_narrows_the_reports_before_the_median(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            _write(root, "a.json", [("docs", 1.0)], 5.0, stage="commit")
            _write(root, "b.json", [("docs", 1.2)], 5.0, stage="commit")
            _write(root, "c.json", [("docs", 9.0)], 20.0, stage="push")
            reports = gate_times._summaries(root)
            commit = {row.section: row for row in gate_times._medians(reports, "commit")}
            push = {row.section: row for row in gate_times._medians(reports, "push")}
        self.assertEqual((commit["docs"].median_seconds, commit["docs"].runs), (1.1, 2))
        self.assertEqual((push["docs"].median_seconds, push["docs"].runs), (9.0, 1))

    def test_a_report_without_a_stage_is_kept_out_of_a_narrowed_read(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            _write(root, "old.json", [("docs", 4.0)], 9.0)
            _write(root, "new.json", [("docs", 1.0)], 5.0, stage="commit")
            self.assertEqual(len(gate_times._medians(gate_times._summaries(root), "commit")), 3)
            self.assertEqual(len(gate_times._medians(gate_times._summaries(root))), 3)

    def test_the_page_headings_read_commit_then_push(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            _write(root, "a.json", [("docs", 1.0)], 5.0, stage="push")
            _write(root, "b.json", [("docs", 1.0)], 5.0, stage="commit")
            self.assertEqual(gate_times._stages(gate_times._summaries(root)), ["commit", "push"])

    def test_a_section_below_the_run_floor_is_marked_thin(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            _write(root, "a.json", [("lint", 1.0), ("types", 9.0)], 10.0)
            _write(root, "b.json", [("lint", 3.0)], 12.0)
            _write(root, "c.json", [("lint", 2.0)], 5.0)
            rows = {row.section: row for row in gate_times._medians(gate_times._summaries(root))}
            text = gate_times._report(root)
        self.assertTrue(rows["types"].thin)
        self.assertFalse(rows["lint"].thin)
        self.assertIn("| thin |", text)
        self.assertIn("rest on fewer than", text)


def render_table_header_only() -> str:
    from scripts.shared.tables import render_table

    return render_table([], ["section", "median_s", "runs", "note"])


if __name__ == "__main__":
    unittest.main()
