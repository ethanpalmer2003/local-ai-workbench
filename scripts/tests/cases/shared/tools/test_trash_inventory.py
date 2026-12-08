"""The trash inventory reads origin records and the cleanup/model_admin layouts."""

import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from scripts.config import project_config as project_cfg
from scripts.config import trash
from scripts.tests.shared.paths import CasePaths
from scripts.tools.diagnostics import trash_inventory


class TrashInventoryTests(unittest.TestCase):
    def test_archive_path_records_where_an_entry_came_from(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            source = root / "frameworks" / "old"
            source.mkdir(parents=True)
            (source / "server.exe").write_bytes(b"exe")
            with patch.object(project_cfg, "BASE_DIR", root):
                archived = trash.archive_path(source, root / "frameworks", reason="replaced by an update")
                assert archived is not None
                origin = trash.read_origin(archived)
                assert origin is not None
                rows = trash_inventory.entries(sizes=False)
            self.assertEqual(archived.parent.name, date.today().isoformat())
            self.assertEqual(origin["source"], "frameworks/old")
            self.assertEqual(origin["reason"], "replaced by an update")
            self.assertEqual(origin["kind"], "directory")
            self.assertEqual([row.entry for row in rows], [archived.name])
            self.assertEqual(rows[0].source, "frameworks/old")

    def test_a_cleanup_folder_is_one_row_and_names_its_deletion_day(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            run = (
                root
                / "trash"
                / "2026-01-02"
                / "cleanup"
                / "runs"
                / "tests"
                / "case"
                / "unreviewed"
                / "1794769213228859900"
            )
            run.mkdir(parents=True)
            (run / "log.txt").write_text("evidence", encoding="utf-8")
            with patch.object(project_cfg, "BASE_DIR", root):
                rows = trash_inventory.entries()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].entry, "runs")
        self.assertEqual(rows[0].reason, "superseded evidence")
        self.assertEqual(rows[0].size_bytes, len("evidence"))
        self.assertEqual(rows[0].deletes, (date(2026, 1, 2) + timedelta(days=2)).isoformat())

    def test_a_model_admin_file_names_the_source_it_was_moved_from(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            carried = root / "trash" / "2026-01-02" / "model_admin" / "1794769213228859900" / "data" / "models"
            carried.mkdir(parents=True)
            (carried / "old.gguf").write_bytes(b"weights")
            with patch.object(project_cfg, "BASE_DIR", root):
                rows = trash_inventory.entries()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].entry, "old.gguf")
        self.assertEqual(rows[0].source, "data/models/old.gguf")
        self.assertEqual(rows[0].reason, "moved by model_admin")
        self.assertEqual(rows[0].size, "7 B")

    def test_the_origin_folder_is_never_a_row(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            source = root / "old.txt"
            source.write_text("moved", encoding="utf-8")
            with patch.object(project_cfg, "BASE_DIR", root):
                trash.archive_path(source, root)
                rows = trash_inventory.entries()
        self.assertEqual(len(rows), 1)
        self.assertNotIn(trash.ORIGIN_DIR, [row.entry for row in rows])


if __name__ == "__main__":
    unittest.main()
