"""Model reference checks cover every production area and every declared workflow stack."""

import json
import tempfile
import unittest
from pathlib import Path

from scripts.config.models import api as model_cfg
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

    def test_quality_records_must_reference_catalog_labels(self):
        catalog = {model.label: model for model in model_cfg.MODELS}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model_quality.json"
            path.write_text(
                json.dumps({"results": [{"model_ids": ["speech/tts/audiocpp/supertonic-3-q8_0", "stale/model"]}]}),
                encoding="utf-8",
            )
            issues = model_references._quality_issues(catalog, path)
        self.assertEqual(len(issues), 1)
        self.assertIn("stale/model", issues[0])

    def test_workflow_model_filenames_must_match_the_catalog(self):
        catalog = {model.label: model for model in model_cfg.MODELS}
        known = model_cfg.path("videogen/ltx-2.5-22b-distilled-UD-Q4_K_XL").name
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "workflow.json"
            path.write_text(
                json.dumps({"nodes": [{"id": 2, "widgets_values_named": {"unet_name": known}}]}), encoding="utf-8"
            )
            self.assertEqual(model_references._workflow_issues(catalog, [path]), [])
            path.write_text(
                json.dumps({"nodes": [{"id": 2, "widgets_values_named": {"unet_name": "stale-model.gguf"}}]}),
                encoding="utf-8",
            )
            issues = model_references._workflow_issues(catalog, [path])
        self.assertEqual(len(issues), 1)
        self.assertIn("stale-model.gguf", issues[0])


if __name__ == "__main__":
    unittest.main()
