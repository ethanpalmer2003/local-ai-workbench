"""A write target is a project_config constant, never a path built from the module's own location."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.review.checks import layout


def issues_for(source: str) -> list[str]:
    """`write_target_issues` for one file's source, with the tree replaced by a temporary folder."""
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "generator.py"
        target.write_text(source, encoding="utf-8")
        with (
            patch.object(layout, "maintained_files", return_value=[target]),
            patch.object(layout.project_cfg, "BASE_DIR", Path(folder)),
        ):
            return layout.write_target_issues()


class WriteTargetTests(unittest.TestCase):
    def test_a_write_to_a_page_path_built_from_the_module_location_is_refused(self):
        source = (
            "from pathlib import Path\n"
            'OUT = Path(__file__).resolve().parent.parent / "tests/notes/GENERATED-X.md"\n'
            'OUT.write_text("x")\n'
        )
        self.assertIn("writes to a path built from __file__", issues_for(source)[0])

    def test_a_write_to_a_project_config_constant_passes(self):
        source = (
            "from scripts.config import project_config as cfg\n"
            'OUT = cfg.TESTS_DIR / "GENERATED-X.md"\nOUT.write_text("x")\n'
        )
        self.assertEqual(issues_for(source), [])

    def test_reading_an_asset_beside_the_module_passes(self):
        source = 'from pathlib import Path\nUI = Path(__file__).parent / "ui"\n(UI / "index.html").read_text()\n'
        self.assertEqual(issues_for(source), [])

    def test_a_write_to_a_parameter_passes(self):
        source = 'def grade(output: Path) -> None:\n    output.write_text("x")\n'
        self.assertEqual(issues_for(source), [])

    def test_a_write_to_a_runtime_run_folder_passes(self):
        source = (
            "def write_run(root: Path, name: str) -> None:\n"
            '    (root / name).write_text("x")\n'
            "def start() -> None:\n"
            "    run = Paths(__file__).new_run()\n"
            '    run.report.write_text("x")\n'
        )
        self.assertEqual(issues_for(source), [])

    def test_an_open_in_write_mode_is_a_write_and_is_refused(self):
        source = 'from pathlib import Path\nP = Path(__file__).parent / "out.log"\nP.open("w").write("x")\n'
        self.assertIn("writes to a path built from __file__", issues_for(source)[0])

    def test_an_open_in_read_mode_passes(self):
        source = 'from pathlib import Path\nP = Path(__file__).parent / "in.log"\nP.open("r").read()\n'
        self.assertEqual(issues_for(source), [])
