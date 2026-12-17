"""Model reference checks cover every production area and every declared workflow stack."""

import tempfile
import unittest
from pathlib import Path

from scripts.review.checks import model_references


class ModelReferenceTests(unittest.TestCase):
    def test_selected_models_are_discovered_from_the_declared_workflow_stacks(self):
        selected = model_references._selected_models()
        self.assertLessEqual(
            {
                "KOBOLD_CHAT.llm_model",
                "KOBOLD_CHAT.tts_model",
                "LANGUAGE_PRACTICE.llm_model",
                "LANGUAGE_PRACTICE.tts_model",
            },
            set(selected),
        )

    def test_link_scan_skips_download_builders_tests_and_bytecode_caches(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for relative in ("config/a.py", "new_area/b.py", "download/c.py", "tests/d.py", "__pycache__/e.py"):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("", encoding="utf-8")
            found = [path.relative_to(root).as_posix() for path in model_references._link_paths(root)]
        self.assertEqual(found, ["config/a.py", "new_area/b.py"])

    def test_literal_model_link_outside_download_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "new_area" / "model.py"
            path.parent.mkdir(parents=True)
            path.write_text('URL = "https://huggingface.co/owner/repo/resolve/main/model.gguf"\n', encoding="utf-8")
            issues = model_references._link_issues([path])
        self.assertEqual(len(issues), 1)
        self.assertIn("Model file link outside the catalog", issues[0])


if __name__ == "__main__":
    unittest.main()
