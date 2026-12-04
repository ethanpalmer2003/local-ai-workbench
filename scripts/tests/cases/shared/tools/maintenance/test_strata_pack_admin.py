import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts.config import trash
from scripts.tools.maintenance import strata_pack_admin


class StrataPackAdminTests(unittest.TestCase):
    def _layout(self, root: Path, name: str = "swift-iq2_xs") -> Path:
        pack = root / "packs" / name
        pack.mkdir(parents=True)
        (pack / "conversions.json").write_text(
            json.dumps(
                {"source_shards": [{"name": "model-00001-of-00002.gguf"}, {"name": "model-00002-of-00002.gguf"}]}
            ),
            encoding="utf-8",
        )
        model = root / "models" / "model"
        model.mkdir(parents=True)
        (model / "model-00001-of-00002.gguf").write_bytes(b"one")
        (model / "model-00002-of-00002.gguf").write_bytes(b"two")
        return pack

    def test_a_pack_lists_its_shards_and_model_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self._layout(root)
            with (
                patch.object(strata_pack_admin, "PACKS", root / "packs"),
                patch.object(strata_pack_admin, "MODELS", root / "models"),
            ):
                self.assertEqual(strata_pack_admin.source_shards("swift-iq2_xs")[0], "model-00001-of-00002.gguf")
                self.assertEqual(strata_pack_admin.model_dirs("swift-iq2_xs"), (root / "models" / "model",))

    def test_remove_moves_the_pack_and_model_folder_to_trash(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pack = self._layout(root)
            with (
                patch.object(strata_pack_admin, "PACKS", root / "packs"),
                patch.object(strata_pack_admin, "MODELS", root / "models"),
                patch.object(strata_pack_admin, "references", return_value=()),
                patch.object(strata_pack_admin.project_cfg, "BASE_DIR", root),
                patch.object(trash, "trash_root", return_value=root / "trash"),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(strata_pack_admin.command_remove("swift-iq2_xs", True, False, []), 0)
            self.assertFalse(pack.exists())
            self.assertFalse((root / "models" / "model").exists())
            self.assertTrue(any((root / "trash").iterdir()))

    def test_remove_refuses_while_a_config_names_the_pack(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pack = self._layout(root)
            with (
                patch.object(strata_pack_admin, "PACKS", root / "packs"),
                patch.object(strata_pack_admin, "MODELS", root / "models"),
                patch.object(strata_pack_admin, "references", return_value=(root / "config.json",)),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(strata_pack_admin.command_remove("swift-iq2_xs", True, False, []), 1)
            self.assertTrue(pack.exists())

    def test_a_short_name_cannot_escape_the_pack_root(self):
        with self.assertRaises(ValueError):
            strata_pack_admin.pack_dir("../outside")


if __name__ == "__main__":
    unittest.main()
