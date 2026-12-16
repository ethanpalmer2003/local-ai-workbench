"""Models page contracts: static and measured VRAM plus merged packages."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from scripts.launchers.workbench import api


class WorkbenchModelTests(unittest.TestCase):
    def test_models_report_estimated_and_measured_vram(self):
        from scripts.launchers.shared.services import vram_estimate

        with TemporaryDirectory() as folder:
            weights = Path(folder) / "weights.gguf"
            weights.write_bytes(
                b"GGUF" + (2).to_bytes(4, "little") + (0).to_bytes(8, "little") + (0).to_bytes(8, "little")
            )
            model = SimpleNamespace(
                label="z/measured", group="z", category="llm-chat", path=weights, filename="weights.gguf", notes=""
            )
            with (
                patch.object(api.model_cfg, "MODELS", [model]),
                patch.object(api, "read_measured_vram", return_value={"z/measured": 1234.5}),
            ):
                rows = api.model_rows()
            self.assertEqual(rows[0]["estimated_vram_mb"], 400.0)
            self.assertEqual(rows[0]["real_vram_mb"], 1234.5)
            measurements = Path(folder) / "measurements.json"
            with patch.object(vram_estimate, "_measured_vram_path", return_value=measurements):
                vram_estimate.record_measured_vram("z/one", 123.46, stage="llm")
                vram_estimate.record_measured_vram("z/two", 67.89)
                self.assertEqual(vram_estimate.read_measured_vram(), {"z/one": 123.5, "z/two": 67.9})

    def test_models_merge_package_members_and_keep_singles_unmerged(self):
        from scripts.config.models.packages import ModelPackage

        with TemporaryDirectory() as folder:
            base = Path(folder)
            first, second, single = base / "first.bin", base / "second.bin", base / "single.bin"
            first.write_bytes(b"x" * (300 * 1024))
            second.write_bytes(b"y" * (512 * 1024))
            single.write_bytes(b"z" * (64 * 1024))
            models = [
                SimpleNamespace(
                    label="z/first", group="z", category="image", path=first, filename="first.bin", notes=""
                ),
                SimpleNamespace(
                    label="z/second", group="z", category="image", path=second, filename="second.bin", notes=""
                ),
                SimpleNamespace(
                    label="z/single", group="z", category="image", path=single, filename="single.bin", notes=""
                ),
            ]
            package = ModelPackage("z/bundle", "image", ("z/first", "z/second"))
            with (
                patch.object(api.model_cfg, "MODELS", models),
                patch.object(api, "PACKAGES", (package,)),
                patch.object(api, "read_measured_vram", return_value={"z/bundle": 500.0}),
            ):
                rows = api.model_rows()
            merged = [row for row in rows if row["merged_from"] is not None]
            unmerged = [row for row in rows if row["merged_from"] is None]
            self.assertEqual([row["id"] for row in merged], ["z/bundle"])
            self.assertEqual([row["id"] for row in unmerged], ["z/single"])
            self.assertEqual(merged[0]["merged_from"], ["z/first", "z/second"])
            self.assertTrue(merged[0]["installed"])
            self.assertEqual(merged[0]["size_bytes"], 812 * 1024)
            self.assertEqual(merged[0]["estimated_vram_mb"], 0.8)
            self.assertEqual(merged[0]["real_vram_mb"], 500.0)
            self.assertIsNone(merged[0]["filename"])
            ignored = ModelPackage("z/ignored", "image", ("z/first", "z/second"), vram_ignore=("z/second",))
            phased = ModelPackage(
                "z/phased", "image", ("z/first", "z/second"), vram_phases=(("z/first",), ("z/second",))
            )
            with (
                patch.object(api.model_cfg, "MODELS", models),
                patch.object(api, "PACKAGES", (ignored, phased)),
                patch.object(api, "read_measured_vram", return_value={}),
            ):
                rows = api.model_rows()
            by_id = {row["id"]: row for row in rows}
            self.assertEqual(by_id["z/ignored"]["estimated_vram_mb"], 0.3)
            self.assertEqual(by_id["z/phased"]["estimated_vram_mb"], 0.5)
            self.assertEqual(by_id["z/ignored"]["notes"], "")

    def test_catalog_packages_reference_catalog_labels_and_categories(self):
        from scripts.config.models import api as model_cfg
        from scripts.config.models.catalog import CATEGORIES
        from scripts.config.models.packages import CPU_ONLY_MODELS, PACKAGES

        labels = {model.label for model in model_cfg.MODELS}
        self.assertTrue(labels >= CPU_ONLY_MODELS)
        for package in PACKAGES:
            self.assertTrue(all(model_cfg.get(label).filename for label in package.members), package.id)
        self.assertEqual(len({package.id for package in PACKAGES}), len(PACKAGES))
        for package in PACKAGES:
            self.assertIn(package.category, CATEGORIES)
            self.assertGreaterEqual(len(package.members), 2)
            self.assertTrue(set(package.members) <= labels, package.id)
            self.assertNotIn(package.id, labels)
            self.assertTrue(set(package.vram_ignore) <= set(package.members), package.id)
            for phase in package.vram_phases:
                self.assertTrue(set(phase) <= set(package.members), package.id)
            self.assertTrue({label for label, _ in package.vram_cpu_moe} <= set(package.members), package.id)

    def test_qwen4_kv_cache_counts_full_attention_layers_only(self):
        from scripts.launchers.shared.services.vram_estimate import _kv_cache_mib

        metadata = {
            "general.architecture": "qwen4exp",
            "qwen4exp.block_count": 8,
            "qwen4exp.attention.head_count_kv": 2,
            "qwen4exp.attention.key_length": 256,
            "qwen4exp.attention.value_length": 256,
            "qwen4exp.full_attention_interval": 4,
        }
        self.assertEqual(_kv_cache_mib(metadata, 1024, 1.0), 2.0)

    def test_models_mark_modifiers_separately_from_models(self):
        with TemporaryDirectory() as folder:
            weights = Path(folder) / "lora.bin"
            weights.write_bytes(b"x" * 16)
            model = SimpleNamespace(
                label="z/lora", group="z", category="image", path=weights, filename="lora/lora.bin", notes=""
            )
            with (
                patch.object(api.model_cfg, "MODELS", [model]),
                patch.object(api, "PACKAGES", ()),
                patch.object(api, "read_measured_vram", return_value={}),
            ):
                rows = api.model_rows()
        self.assertTrue(rows[0]["modifier"])
        self.assertIsNone(rows[0]["merged_from"])


if __name__ == "__main__":
    unittest.main()
