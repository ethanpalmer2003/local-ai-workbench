"""Local state warnings name expired trash and Hub cache use without deleting them."""

import unittest
from datetime import date, timedelta
from pathlib import Path

from scripts.shared.io.paths import display_path
from scripts.tests.shared.paths import CasePaths
from scripts.tools.maintenance.local_state import _hub_cache_warnings, _trash_warnings


class LocalStateTrashTests(unittest.TestCase):
    def test_expired_trash_is_a_warning(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder) / "trash"
            expired = root / (date.today() - timedelta(days=3)).isoformat()
            expired.mkdir(parents=True)
            (expired / "held.txt").write_text("held", encoding="utf-8")
            warnings = _trash_warnings(root)
        self.assertEqual(len(warnings), 1)
        self.assertIn("Expired trash folder", warnings[0])
        self.assertIn("past the 2 day expiry", warnings[0])

    def test_hub_cache_check_reports_use_without_deleting(self):
        with CasePaths(__file__).temporary_directory() as folder:
            hub = Path(folder) / "hub"
            used = hub / "models--org--used" / "snapshots" / "rev"
            used.mkdir(parents=True)
            (used / "model.gguf").write_bytes(b"used")
            registered = hub / "models--org--kokoro" / "snapshots" / "rev"
            registered.mkdir(parents=True)
            (registered / "kokoro.onnx").write_bytes(b"kokoro")
            (hub / "models--org--kokoro" / ".lemonade_registry.json").write_text("{}", encoding="utf-8")
            unused = hub / "datasets--org--unused" / "snapshots" / "rev"
            unused.mkdir(parents=True)
            (unused / "data.parquet").write_bytes(b"data")
            partial = hub / "models--org--partial" / "snapshots" / "rev"
            partial.mkdir(parents=True)
            (partial / "weights.gguf.partial").write_bytes(b"partial")
            warnings = _hub_cache_warnings(hub, references="org/used")
            self.assertEqual(len(warnings), 4)
            text = "\n".join(warnings)
            self.assertIn(f"Hub cache referenced: {display_path(hub / 'models--org--used')}", text)
            self.assertIn(f"Hub cache registered by Lemonade: {display_path(hub / 'models--org--kokoro')}", text)
            self.assertIn(f"Hub cache unreferenced: {display_path(hub / 'datasets--org--unused')}", text)
            self.assertIn(f"Hub cache partial: {display_path(hub / 'models--org--partial')}", text)
            self.assertTrue((used / "model.gguf").is_file())
            self.assertTrue((unused / "data.parquet").is_file())
            self.assertTrue((partial / "weights.gguf.partial").is_file())


if __name__ == "__main__":
    unittest.main()
