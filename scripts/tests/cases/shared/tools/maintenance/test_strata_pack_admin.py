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


class StrataMtpTests(unittest.TestCase):
    _FACTS = {
        "revision": "a" * 40,
        "repo": "Qwen/Qwen4-35B-A3B",
        "chain": ["tools/mtp_fetch.py", "tools/mtp_pack.py", "tools/mtp_rt.py"],
        "workdir": "mtp-bf16",
        "packed": "mtp-q8_0.gguf",
        "runtime": "mtp-rt",
    }

    def _folder(self, root: Path) -> Path:
        folder = root / "models" / "qwen4"
        (folder / "mtp-bf16").mkdir(parents=True)
        (folder / "mtp-bf16" / "mtp-local-work-manifest.json").write_text(
            json.dumps([{"name": "mtp.a", "shard": "model-00001-of-00002.safetensors"}]), encoding="utf-8"
        )
        rt = folder / "mtp-rt"
        rt.mkdir()
        (rt / "dense.bin").write_bytes(b"dense")
        (rt / "experts.bin").write_bytes(b"experts")
        return folder

    def test_the_recorded_shards_come_from_the_fetch_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = self._folder(Path(temp))
            self.assertEqual(
                strata_pack_admin.mtp_source_shards(folder / "mtp-bf16"), ("model-00001-of-00002.safetensors",)
            )

    def test_equal_pins_report_no_changed_shards_without_a_request(self):
        self.assertEqual(strata_pack_admin.changed_shards(("x",), "repo", "a" * 40, "a" * 40), ())

    def test_check_warns_when_the_pinned_source_shards_moved(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = self._folder(Path(temp))
            with (
                patch.object(strata_pack_admin, "app_mtp", return_value=dict(self._FACTS)),
                patch.object(strata_pack_admin, "model_folder", return_value=folder),
                patch.object(strata_pack_admin, "hub_revision", return_value="b" * 40),
                patch.object(strata_pack_admin, "changed_shards", return_value=("model-00001-of-00002.safetensors",)),
                redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(strata_pack_admin.command_mtp_check("pack"), 1)
            self.assertIn("refresh pack --revision latest", output.getvalue())

    def test_check_reads_the_revision_recorded_by_a_refresh(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = self._folder(Path(temp))
            (folder / "mtp-bf16" / "mtp-local-work-manifest.json").unlink()
            (folder / "mtp-rt" / "source.json").write_text(
                json.dumps({"revision": "b" * 40, "shards": ["x"]}), encoding="utf-8"
            )
            with (
                patch.object(strata_pack_admin, "app_mtp", return_value=dict(self._FACTS)),
                patch.object(strata_pack_admin, "model_folder", return_value=folder),
                patch.object(strata_pack_admin, "hub_revision", return_value="b" * 40),
                redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(strata_pack_admin.command_mtp_check("pack"), 0)
            self.assertIn("built from latest shards", output.getvalue())

    def test_refresh_is_a_dry_run_unless_applied(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = self._folder(Path(temp))
            service = type("Service", (), {"control_dir": Path(temp) / "control", "port": 1})()
            with (
                patch.object(strata_pack_admin, "app_mtp", return_value=dict(self._FACTS)),
                patch.object(strata_pack_admin, "model_folder", return_value=folder),
                patch.object(strata_pack_admin.agent_settings, "STRATA_SERVICE", service),
                redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(strata_pack_admin.command_refresh("pack", "pinned", False), 0)
            self.assertIn("[NEXT] --apply", output.getvalue())
            self.assertTrue((folder / "mtp-rt" / "dense.bin").is_file())


if __name__ == "__main__":
    unittest.main()
