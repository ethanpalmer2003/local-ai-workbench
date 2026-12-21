"""Configuration ownership, synchronization preview and replacement preservation."""

import contextlib
import io
import json
import unittest
from pathlib import Path

from scripts.config import sync_configs as sync
from scripts.config.models import api as models
from scripts.config.speech.both.audiocpp import server
from scripts.tests.shared.paths import CasePaths


class ConfigSyncTests(unittest.TestCase):
    def test_preview_is_read_only_and_apply_preserves_replaced_files(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            target = root / "comfy/file.json"
            target.parent.mkdir()
            target.write_bytes(b"old")
            saved = []

            def archive(path, _root):
                saved.append(path.read_bytes())
                path.rename(root / "preserved.json")

            seams = sync.SyncSeams(
                installation=target.parent,
                state_dir=root / "state",
                files_provider=lambda _config, _installation: {target: b"new"},
                archiver=archive,
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(sync._sync_comfyui(seams=seams), [target])
                self.assertEqual(target.read_bytes(), b"old")
                self.assertEqual(saved, [])
                self.assertEqual(sync._sync_comfyui(True, seams=seams), [target])
                self.assertEqual(saved, [b"old"])
                self.assertEqual(target.read_bytes(), b"new")
                self.assertEqual(sync._sync_comfyui(True, seams=seams), [])
                self.assertEqual(len(saved), 1)

    def test_removed_managed_workflow_is_preserved_and_unrelated_files_are_left_alone(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            installation = root / "comfy"
            workflows = installation / "user/default/workflows"
            workflows.mkdir(parents=True)
            owned, unrelated = workflows / "owned.json", workflows / "personal.json"
            unrelated.write_bytes(b"personal")
            managed: dict[Path, bytes] = {owned: b"tracked"}

            def archive(path: Path, _root: Path) -> None:
                path.rename(root / "retired.json")

            def seams() -> sync.SyncSeams:
                return sync.SyncSeams(
                    installation=installation,
                    state_dir=root / "state",
                    files_provider=lambda _config, _installation: dict(managed),
                    archiver=archive,
                )

            with contextlib.redirect_stdout(io.StringIO()):
                sync._sync_comfyui(True, seams=seams())
                owned.write_bytes(b"local edits")
                managed.clear()
                record = sync._workflow_record(root / "state")
                before = record.read_bytes()
                self.assertEqual(sync._sync_comfyui(seams=seams()), [owned])
                self.assertEqual(owned.read_bytes(), b"local edits")
                self.assertEqual(record.read_bytes(), before)
                self.assertEqual(sync._sync_comfyui(True, seams=seams()), [owned])
            self.assertEqual((root / "retired.json").read_bytes(), b"local edits")
            self.assertEqual(unrelated.read_bytes(), b"personal")
            self.assertEqual(json.loads(record.read_text())["workflows"], [])

    def test_invalid_workflow_ownership_cannot_escape_the_workflow_folder(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            record = root / "record.json"
            record.write_text(
                json.dumps({"installation": root.resolve().as_posix(), "workflows": ["../personal.json"]})
            )
            with self.assertRaisesRegex(ValueError, "workflow name"):
                sync._workflow_retirements({}, record, installation=root)

    def test_audio_settings_use_catalog_paths_and_are_independent_copies(self):
        config = server.read()
        known = {model.path.as_posix() for model in models.MODELS}
        self.assertTrue(all(model["path"] in known for model in config["models"]))
        config["models"].clear()
        self.assertTrue(server.read()["models"])

    def test_missing_source_folder_aborts_without_retiring_anything(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            archived: list[Path] = []
            seams = sync.SyncSeams(
                installation=root,
                config_dir=root / "missing",
                state_dir=root / "state",
                archiver=lambda path, _root: archived.append(path),
            )
            with self.assertRaisesRegex(FileNotFoundError, "extra_model_paths.yaml"):
                sync._sync_comfyui(True, seams=seams)
            self.assertEqual(archived, [])

    def test_ownership_from_another_installation_is_not_reused(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            record = root / "record.json"
            record.write_text(json.dumps({"installation": "C:/other/comfy", "workflows": ["owned.json"]}))
            self.assertEqual(sync._workflow_retirements({}, record, installation=root), [])

    def test_audio_base_changes_are_read_without_regeneration(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "server.json"
            path.write_text(json.dumps({"backend": "vulkan", "models": []}), encoding="utf-8")
            self.assertEqual(server.read(path)["backend"], "vulkan")
            path.write_text(json.dumps({"backend": "cpu", "models": []}), encoding="utf-8")
            self.assertEqual(server.read(path)["backend"], "cpu")

    def test_gemma4_tokenizer_patch_is_applied_and_idempotent(self):
        with CasePaths(__file__).temporary_directory() as folder:
            installation = Path(folder)
            target = installation / sync.GEMMA4_TOKENIZER
            target.parent.mkdir(parents=True)
            target.write_text("class _Gemma4Tokenizer:\n" + sync.GEMMA4_TOKENIZER_OLD, encoding="utf-8")
            patched = sync._gemma4_tokenizer_patch(installation)
            assert patched is not None
            patched_path, patched_content = patched
            self.assertEqual(patched_path, target)
            self.assertIn(sync.GEMMA4_TOKENIZER_NEW, patched_content.decode("utf-8"))
            target.write_bytes(patched_content)
            again = sync._gemma4_tokenizer_patch(installation)
            assert again is not None
            again_path, again_content = again
            self.assertEqual(again_path, target)
            self.assertEqual(again_content, patched_content)
            target.write_text("class _Gemma4Tokenizer:\n    pass\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "patch target changed"):
                sync._gemma4_tokenizer_patch(installation)
