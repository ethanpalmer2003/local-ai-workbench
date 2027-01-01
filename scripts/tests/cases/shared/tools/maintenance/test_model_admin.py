import contextlib
import hashlib
import io
import json
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from typing import Any, cast

from scripts.config import project_config as project_cfg
from scripts.config.llamacpp.profiles import LLMProfile
from scripts.config.models import api as model_cfg
from scripts.config.models import catalog
from scripts.config.models.types import ModelDownload
from scripts.tests.shared.paths import CasePaths
from scripts.tools.maintenance import model_admin, model_admin_labels, model_admin_support, model_evidence


def _offline_hub() -> model_admin.updates.Hub:
    return cast(model_admin.updates.Hub, object())


def _seam_catalog(
    root: Path, entries: list[dict[str, Any]], **overrides: Any
) -> tuple[Path, Path, list[bool], model_admin.AdminSeams]:
    catalog_file = root / "catalog.json"
    catalog.save_catalog(entries, catalog_file)
    ids_file = root / "ids.py"
    syncs: list[bool] = []
    settings: dict[str, Any] = {
        "run_model_sync": lambda: syncs.append(True) or 0,
        "backup_file": lambda _item, _stamp: None,
        "catalog_path": catalog_file,
        "ids_path": ids_file,
    }
    settings.update(overrides)
    return catalog_file, ids_file, syncs, model_admin.AdminSeams(**settings)


class ModelAdminTests(unittest.TestCase):
    qwen4 = "llm/coding_models/Qwen4-35B-A3B-UD-IQ4_XS.gguf"

    def test_where_finds_catalog_and_profile_references(self):
        model = model_admin._model_for(self.qwen4)
        refs, warnings = model_admin.references(model)
        sources = {ref.source for ref in refs}
        self.assertTrue(any(source.startswith("download catalog:") for source in sources))
        self.assertTrue(any(source.startswith("LLAMACPP_PROFILES[") for source in sources))
        self.assertEqual(warnings, [])
        self.assertTrue(model_admin._mentions(model))

    def test_catalog_entry_lives_in_json_and_generated_ids(self):
        """ids.py covers the tracked catalog. MODELS also merges the local overlay."""
        model = model_admin._model_for(self.qwen4)
        self.assertEqual(model.category, "llm-coding")
        self.assertEqual(model_admin.catalog.CATALOG_PATH.name, "catalog.json")
        self.assertIn(self.qwen4, model_admin._entry_json(model))
        self.assertNotIn("in_use", model_admin._entry_json(model))
        self.assertTrue(model_admin.catalog.ids_match())
        public = model_admin.catalog.load_catalog(overlay=False)
        self.assertEqual({str(item) for item in model_cfg.ModelId}, {item.label for item in public})
        self.assertTrue({item.label for item in public} <= {item.label for item in model_cfg.MODELS})

    def test_temp_catalog_round_trip_keeps_paths_and_ids(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            catalog_path = root / "catalog.json"
            ids_path = root / "ids.py"
            entries = [model_admin.catalog.entry_dict(model_admin._model_for(self.qwen4))]
            model_admin.catalog.save_catalog(entries, catalog_path)
            models = model_admin.catalog.load_catalog(catalog_path)
            self.assertEqual([model.label for model in models], [self.qwen4])
            model_admin.catalog.write_ids(models, ids_path)
            self.assertTrue(model_admin.catalog.ids_match(models, ids_path))

    def test_strip_references_removes_only_standalone_lines(self):
        model = model_admin._model_for(self.qwen4)
        with CasePaths(__file__).temporary_directory() as folder:
            source = Path(folder) / "labels.py"
            source.write_text(f'LABELS = (\n    "{model.label}",\n    "keep/{model.label}",\n)\n', encoding="utf-8")
            seams = model_admin.AdminSeams(rewrite_files=lambda *_args: [source])
            changed, leftovers = model_admin._strip_references(model, False, False, seams=seams)
            self.assertEqual(len(changed), 1)
            self.assertNotIn(f'"{model.label}"', changed[0][1])
            self.assertEqual(len(leftovers), 1)
            self.assertIn("keep/", leftovers[0])

    def test_strip_references_prunes_metadata_rows_that_become_empty(self):
        model = model_admin._model_for(self.qwen4)
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            languages = root / "model_languages.json"
            languages.write_text(
                json.dumps(
                    {
                        "models": [
                            {"distribution": "gone", "model_ids": [model.label]},
                            {"distribution": "kept", "model_ids": [model.label, "other/model"]},
                            {"distribution": "unrelated", "model_ids": ["other/model"]},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            quality = root / "model_quality.json"
            quality.write_text(
                json.dumps(
                    {
                        "results": [
                            {"publisher_model": "gone", "model_ids": [model.label]},
                            {"publisher_model": "unrelated", "model_ids": ["other/model"]},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            seams = model_admin.AdminSeams(
                rewrite_files=lambda *_args: [languages, quality], catalog_path=root / "catalog.json"
            )
            changed, leftovers = model_admin._strip_references(model, True, False, seams=seams)
        self.assertEqual(leftovers, [])
        updated = {path.name: json.loads(text) for path, text in changed}
        self.assertEqual(
            updated["model_languages.json"]["models"],
            [
                {"distribution": "kept", "model_ids": ["other/model"]},
                {"distribution": "unrelated", "model_ids": ["other/model"]},
            ],
        )
        self.assertEqual(
            updated["model_quality.json"]["results"], [{"publisher_model": "unrelated", "model_ids": ["other/model"]}]
        )

    def test_strip_references_refuses_a_count_that_moved_since_the_scan(self):
        model = model_admin._model_for(self.qwen4)
        with CasePaths(__file__).temporary_directory() as folder:
            source = Path(folder) / "labels.py"
            source.write_text(f'LABELS = (\n    "{model.label}",\n)\n', encoding="utf-8")
            seams = model_admin.AdminSeams(rewrite_files=lambda *_args: [source])
            changed, leftovers = model_admin._strip_references(model, False, False, {source: 2}, seams=seams)
            self.assertEqual(changed, [])
            self.assertEqual(len(leftovers), 1)
            self.assertIn("expected to remove 2", leftovers[0])

    def test_remove_with_a_target_uses_replacement(self):
        model = model_admin._model_for(self.qwen4)
        calls: list[tuple[object, ...]] = []

        def replace(*args: object) -> int:
            calls.append(args)
            return 0

        seams = model_admin.AdminSeams(command_replace=replace)
        self.assertEqual(
            model_admin._command_remove(
                model, apply=False, to="llm/multilingual_models/gemma-4-E4B-it-IQ4_XS.gguf", seams=seams
            ),
            0,
        )
        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0][0], model)

    def test_remove_refuses_a_referenced_model_without_moving_it(self):
        model = model_admin._model_for(self.qwen4)
        if not model.path.is_file():
            self.skipTest("this model's weights are not installed in this checkout")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(model_admin._command_remove(model, apply=False), 1)
        self.assertIn("[FAIL] Refusing removal", output.getvalue())
        self.assertTrue(model.path.is_file())

    def test_remove_dry_run_plans_trash_without_touching_an_unreferenced_file(self):
        with CasePaths(__file__).temporary_directory() as folder:
            token = uuid.uuid4().hex
            source = Path(folder) / f"temp-{token}.gguf"
            source.write_bytes(b"weights")
            model = ModelDownload("llamacpp", f"test/temp-{token}", None, str(source))
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(model_admin._command_remove(model, apply=False), 0)
            self.assertTrue(source.is_file())
            self.assertIn("[NEXT] --apply", output.getvalue())
            self.assertIn("trash", output.getvalue())

    def test_trash_target_stays_under_project_trash(self):
        installed = project_cfg.HF_HOME_DIR / "models/example.gguf"
        target = model_admin._trash_target(installed, "stamp")
        self.assertIn("trash", target.parts)
        self.assertIn("model_admin", target.parts)

    def test_path_matches_split_gguf_parts(self):
        base = project_cfg.DATA_DIR / "models/foo-00001-of-00003.gguf"
        part = project_cfg.DATA_DIR / "models/foo-00002-of-00003.gguf"
        self.assertTrue(model_admin._path_matches(part, base))
        self.assertFalse(model_admin._path_matches(project_cfg.DATA_DIR / "models/bar.gguf", base))

    def test_purge_removes_pruned_package_mentions_from_the_blocker_list(self):
        model = model_admin._model_for("asr/qwen3-asr-0.6b-q8_0/Qwen3-ASR-0.6B-Q8_0.gguf")
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            packages_file = root / "packages.py"
            packages_file.write_text(
                "PACKAGES = (\n"
                "    ModelPackage(\n"
                '        "asr/test",\n'
                '        "asr",\n'
                f'        ("{model.label}",),\n'
                "    ),\n"
                ")\n",
                encoding="utf-8",
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = model_admin._command_remove(
                    model,
                    apply=False,
                    strip=True,
                    seams=model_admin.AdminSeams(
                        references=lambda _model: ([], []),
                        mentions=lambda _model: [model_admin_support.Mention(packages_file, 5, model.label)],
                        installed_files=lambda _model: [],
                        rewrite_files=lambda *_args: [packages_file],
                        catalog_path=root / "catalog.json",
                    ),
                )
        self.assertEqual(result, 0, output.getvalue())
        self.assertNotIn("[FAIL] Refusing removal", output.getvalue())

    def test_remove_apply_edits_catalog_and_moves_weights(self):
        model = model_admin._model_for(self.qwen4)
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            source = root / "weights.gguf"
            source.write_bytes(b"weights")
            catalog_file = root / "catalog.json"
            catalog.save_catalog([catalog.entry_dict(model)], catalog_file)
            ids_file = root / "ids.py"
            backups: list[Path] = []
            trashed: list[Path] = []
            syncs: list[bool] = []

            def backup(item: Path, _stamp: str) -> Path:
                backups.append(item)
                return item

            seams = model_admin.AdminSeams(
                references=lambda _model: ([], []),
                mentions=lambda _model: [],
                installed_files=lambda _model: [source],
                find_evidence_runs=lambda _needles, _active: [],
                run_model_sync=lambda: syncs.append(True) or 0,
                backup_file=backup,
                move_to_trash=lambda item, _stamp: trashed.append(item),
                catalog_path=catalog_file,
                ids_path=ids_file,
            )
            self.assertEqual(model_admin._command_remove(model, apply=True, seams=seams), 0)
            self.assertEqual(catalog.load_entries(catalog_file), [])
            self.assertTrue(ids_file.is_file())
            self.assertEqual(trashed, [source])
            self.assertEqual(backups, [catalog_file])
            self.assertEqual(syncs, [True])

    def test_replace_apply_rewrites_active_references_and_retires_old(self):
        old = model_admin._model_for(self.qwen4)
        new = model_admin._model_for("llm/multilingual_models/gemma-4-E4B-it-IQ4_XS.gguf")
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            source = root / "config.py"
            source.write_text(f'MODEL = "{old.label}"\n', encoding="utf-8")
            catalog_file, ids_file, syncs, seams = _seam_catalog(
                root,
                [catalog.entry_dict(old), catalog.entry_dict(new)],
                references=lambda _model: ([], []),
                mentions=lambda _model: [],
                rewrite_files=lambda *_args: [source],
                installed_files=lambda _model: [],
            )
            self.assertEqual(
                model_admin.command_replace(old, new, apply=True, include_docs=False, include_tests=False, seams=seams),
                0,
            )
            self.assertIn(new.label, source.read_text(encoding="utf-8"))
            self.assertEqual([entry["label"] for entry in catalog.load_entries(catalog_file)], [new.label])
            self.assertTrue(ids_file.is_file())
            self.assertEqual(syncs, [True])

    def test_rename_apply_rewrites_references_and_moves_the_weight(self):
        old = model_admin._model_for("videogen/vae/ltx-2.5-video-vae-bf16.safetensors")
        new_label = "videogen/vae/ltx-2.5-video-vae-bf16.safetensors-renamed"
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            source = root / "config.py"
            source.write_text(f'MODEL = "{old.label}"\n', encoding="utf-8")
            moved: list[tuple[Path, Path]] = []
            catalog_file, ids_file, syncs, seams = _seam_catalog(
                root,
                [catalog.entry_dict(old)],
                references=lambda _model: ([], []),
                mentions=lambda _model: [],
                rewrite_files=lambda *_args: [source],
                move_path=lambda source_path, target_path: moved.append((source_path, target_path)),
            )
            self.assertEqual(model_admin.command_rename(old, new_label, apply=True, include_docs=False, seams=seams), 0)
            self.assertIn(new_label, source.read_text(encoding="utf-8"))
            entries = catalog.load_entries(catalog_file)
            self.assertEqual([entry["label"] for entry in entries], [new_label])
            self.assertEqual(entries[0]["filename"], "vae/ltx-2.5-video-vae-bf16.safetensors-renamed")
            self.assertEqual(moved, [(old.path, old.path.with_name("ltx-2.5-video-vae-bf16.safetensors-renamed"))])
            self.assertTrue(ids_file.is_file())
            self.assertEqual(syncs, [True])

    def test_relocate_moves_weight_and_updates_the_path_derived_label(self):
        old = model_admin._model_for("videogen/vae/ltx-2.5-video-vae-bf16.safetensors")
        filename = "vae/ltx-2.5-video-vae-bf16-v2.safetensors"
        new_label = "videogen/" + filename
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            source = root / "config.py"
            source.write_text(f'MODEL = "{old.label}"\n', encoding="utf-8")
            moved: list[tuple[Path, Path]] = []
            catalog_file, ids_file, syncs, seams = _seam_catalog(
                root,
                [catalog.entry_dict(old)],
                references=lambda _model: ([], []),
                mentions=lambda _model: [],
                rewrite_files=lambda *_args: [source],
                move_path=lambda source_path, target_path: moved.append((source_path, target_path)),
            )
            self.assertEqual(model_admin.command_relocate(old, filename, apply=True, seams=seams), 0)
            self.assertIn(new_label, source.read_text(encoding="utf-8"))
            entries = catalog.load_entries(catalog_file)
            self.assertEqual([(entry["label"], entry["filename"]) for entry in entries], [(new_label, filename)])
            self.assertEqual(moved, [(old.path, old.path.with_name("ltx-2.5-video-vae-bf16-v2.safetensors"))])
            self.assertTrue(ids_file.is_file())
            self.assertEqual(syncs, [True])

    def test_recategorize_apply_changes_only_the_category_within_its_stage(self):
        model = model_admin._model_for(self.qwen4)
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            catalog_file, _ids_file, syncs, seams = _seam_catalog(root, [catalog.entry_dict(model)])
            self.assertEqual(model_admin.command_recategorize(model, "llm-chat", apply=True, seams=seams), 0)
            entries = catalog.load_entries(catalog_file)
            self.assertEqual(entries[0]["label"], model.label)
            self.assertEqual(entries[0]["category"], "llm-chat")
            self.assertEqual(entries[0]["filename"], model.filename)
            self.assertEqual(syncs, [True])

    def test_recategorize_refuses_a_category_from_another_stage_root(self):
        model = model_admin._model_for("videogen/vae/ltx-2.5-video-vae-bf16.safetensors")
        with CasePaths(__file__).temporary_directory():
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(model_admin.command_recategorize(model, "image", apply=False), 1)
        self.assertIn("[FAIL]", output.getvalue())

    def test_replacement_does_not_corrupt_a_longer_prefix_label(self):
        old = ModelDownload(
            "imagegen",
            "image/flux2-vae.safetensors",
            None,
            "image/flux2-vae.safetensors",
            filename="flux2-vae.safetensors",
        )
        new = ModelDownload(
            "imagegen",
            "image/flux2-vae-v2.safetensors",
            None,
            "image/flux2-vae-v2.safetensors",
            filename="flux2-vae-v2.safetensors",
        )
        with CasePaths(__file__).temporary_directory() as folder:
            source = Path(folder) / "refs.py"
            source.write_text(
                'A = "image/flux2-vae.safetensors"\n'
                'B = "image/flux2-vae-small.safetensors"\n'
                'C = "flux2-vae.safetensors"\n'
                'D = "flux2-vae-small.safetensors"\n',
                encoding="utf-8",
            )
            seams = model_admin.AdminSeams(rewrite_files=lambda *_args: [source])
            changed = model_admin_labels._replacement_changes(old, new, False, False, seams=seams)
            text = changed[0][1]
        self.assertIn('A = "image/flux2-vae-v2.safetensors"', text)
        self.assertIn('B = "image/flux2-vae-small.safetensors"', text)
        self.assertIn('C = "flux2-vae-v2.safetensors"', text)
        self.assertIn('D = "flux2-vae-small.safetensors"', text)

    def test_normalize_removes_stored_group_field(self):
        model = model_admin._model_for(self.qwen4)
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            catalog_file = root / "catalog.json"
            catalog_file.write_text(
                json.dumps({"version": 1, "models": [{**catalog.entry_dict(model), "group": model.group}]}),
                encoding="utf-8",
            )
            ids_file = root / "ids.py"
            backups: list[Path] = []
            syncs: list[bool] = []
            seams = model_admin.AdminSeams(
                backup_file=lambda path, _stamp: backups.append(path),
                run_model_sync=lambda: syncs.append(True) or 0,
                catalog_path=catalog_file,
                ids_path=ids_file,
            )
            self.assertEqual(model_admin.normalize_catalog(True, seams=seams), 0)
            entries = json.loads(catalog_file.read_text(encoding="utf-8"))["models"]
            self.assertNotIn("group", entries[0])
            self.assertEqual(backups, [catalog_file])
            self.assertEqual(syncs, [True])
            self.assertTrue(ids_file.is_file())

    def test_replace_dry_run_prints_the_label_and_file_substitution(self):
        old = model_admin._model_for(self.qwen4)
        new = model_admin._model_for("llm/multilingual_models/gemma-4-E4B-it-IQ4_XS.gguf")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(
                model_admin.command_replace(old, new, apply=False, include_docs=False, include_tests=False), 0
            )
        text = output.getvalue()
        self.assertIn(f"{old.label} -> {new.label}", text)
        self.assertIn(f"{old.path.name} -> {new.path.name}", text)
        self.assertIn("[NEXT] --apply", text)

    def test_model_sync_warnings_do_not_fail_a_completed_change(self):
        result = subprocess.CompletedProcess([], 1, "[WARN] Unreferenced: private.bin\n", "")
        seams = model_admin.AdminSeams(subprocess_run=lambda *_args, **_kwargs: result)
        self.assertEqual(model_admin.run_model_sync(seams=seams), 0)

    def test_model_sync_failure_still_fails(self):
        result = subprocess.CompletedProcess([], 1, "[FAIL] catalog mismatch\n", "")
        seams = model_admin.AdminSeams(subprocess_run=lambda *_args, **_kwargs: result)
        self.assertEqual(model_admin.run_model_sync(seams=seams), 1)


class DigestRecordingTests(unittest.TestCase):
    def _model(self, root: Path, label: str, content: bytes) -> ModelDownload:
        (root / "weights.gguf").write_bytes(content)
        return ModelDownload("a", label, "https://huggingface.co/o/r/blob/main/weights.gguf", "weights.gguf")

    def test_a_matching_file_records_the_hub_digest(self):
        digest = hashlib.sha256(b"weights").hexdigest()
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            model = self._model(root, "a/good", b"weights")
            catalog_file = root / "catalog.json"
            saved: list[tuple[list[dict[str, Any]], Path | None]] = []
            written: list[bool] = []
            backups: list[Path] = []

            def save(entries: list[dict[str, Any]], path: Path | None) -> None:
                saved.append((entries, path))

            def backup(item: Path, _stamp: str) -> None:
                backups.append(item)

            seams = model_admin.AdminSeams(
                models=(model,),
                data_dir=root,
                hub_factory=_offline_hub,
                hub_digest=lambda _model, _api: digest,
                entry_home=lambda _label: catalog_file,
                load_entries=lambda _path: [{"label": "a/good"}],
                save_catalog=save,
                write_ids=lambda: written.append(True),
                backup_file=backup,
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(model_admin._command_digests(apply=True, seams=seams), 0)
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0][0][0]["sha256"], digest)
            self.assertEqual(saved[0][1], catalog_file)
            self.assertEqual(written, [True])
            self.assertEqual(backups, [catalog_file])

    def _digest_seams(self, root: Path, model: ModelDownload, digest: str, *, write: bool = False):
        saved: list[list[dict[str, Any]]] = []
        written: list[bool] = []

        def save(entries: list[dict[str, Any]], _path: Path | None) -> None:
            saved.append(entries)

        seams = model_admin.AdminSeams(
            models=(model,),
            data_dir=root,
            hub_factory=_offline_hub,
            hub_digest=lambda _model, _api: digest,
            save_catalog=save,
            write_ids=(lambda: written.append(True)) if write else None,
        )
        return seams, saved, written

    def test_a_file_that_does_not_match_is_reported_and_not_recorded(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            model = self._model(root, "a/drifted", b"other")
            seams, saved, _written = self._digest_seams(root, model, "0" * 64)
            with contextlib.redirect_stdout(output := io.StringIO()):
                self.assertEqual(model_admin._command_digests(apply=True, seams=seams), 1)
        self.assertEqual(saved, [])
        self.assertIn("MISMATCH", output.getvalue())

    def test_a_dry_run_writes_nothing(self):
        digest = hashlib.sha256(b"weights").hexdigest()
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            model = self._model(root, "a/good", b"weights")
            seams, saved, written = self._digest_seams(root, model, digest, write=True)
            with contextlib.redirect_stdout(output := io.StringIO()):
                self.assertEqual(model_admin._command_digests(apply=False, seams=seams), 0)
            self.assertEqual(saved, [])
            self.assertEqual(written, [])
        self.assertIn("[NEXT] --apply", output.getvalue())


class ProfileRetirementTests(unittest.TestCase):
    label = "llm/coding_models/Qwen4-35B-A3B-UD-IQ4_XS.gguf"

    def _profiles(self) -> dict[str, LLMProfile]:
        return {
            "qwen4": LLMProfile(model=self.label, ini="qwen4.ini", extra_args={"ctx-size": "32768"}),
            "other": LLMProfile(model="llm/multilingual_models/gemma-4-E4B-it-IQ4_XS.gguf", ini="gemma.ini"),
        }

    def _text(self) -> str:
        return (
            "# - a comment over the base\n"
            f'BASE = model_base("{self.label}", "qwen4.ini")\n'
            'P32 = with_extra(BASE, **{"ctx-size": "32768"})\n'
            'OTHER = model_base("llm/multilingual_models/gemma-4-E4B-it-IQ4_XS.gguf", "gemma.ini")\n'
            'LLAMACPP_PROFILES = {"qwen4": P32, "other": OTHER}\n'
            "def helper():\n"
            "    return BASE\n"
        )

    def test_plan_removes_matching_assignments_and_reports_helpers(self):
        model = model_admin._model_for(self.label)
        plan = model_admin.retirement_plan(model, self._text(), self._profiles())
        self.assertEqual(plan.names, ("qwen4",))
        self.assertEqual(plan.removed, ("BASE", "P32"))
        self.assertNotIn("P32 = ", plan.updated_text)
        self.assertIn("OTHER", plan.updated_text)
        self.assertIn('"other": OTHER', plan.updated_text)
        self.assertEqual(plan.entries["qwen4"]["ini"], "qwen4.ini")
        self.assertEqual(plan.inis, ("qwen4.ini",))
        self.assertEqual(plan.leftovers, ("helper function helper still references BASE",))

    def test_no_matching_profile_is_a_noop(self):
        model = model_admin._model_for(self.label)
        text = self._text()
        plan = model_admin.retirement_plan(model, text, {})
        self.assertEqual(plan.names, ())
        self.assertEqual(plan.updated_text, text)

    def _evidence_run(self, root: Path, relative: str, report_text: str) -> Path:
        run = root / relative
        artifacts = run / "artifacts"
        artifacts.mkdir(parents=True)
        (artifacts / "report.json").write_text(report_text, encoding="utf-8")
        return run

    def test_evidence_sweep_moves_only_runs_naming_no_active_model(self):
        with tempfile.TemporaryDirectory() as folder:
            benchmarks = Path(folder) / "benchmarks"
            tests = Path(folder) / "tests"
            gone = self._evidence_run(benchmarks, "llm/bench/unreviewed/2026-01-01/111", '{"model": "gone-model"}')
            comparative = self._evidence_run(
                tests, "llm/bench/unreviewed/2026-01-01/222", '{"models": ["gone-model", "active-model"]}'
            )
            active_only = self._evidence_run(benchmarks, "llm/bench/unreviewed/2026-01-01/333", '{"model": "active"}')
            already = self._evidence_run(
                benchmarks, "removed/llm/bench/unreviewed/2026-01-01/444", '{"model": "gone-model"}'
            )
            roots = (benchmarks, tests)
            runs = model_evidence.find_evidence_runs({"gone-model"}, {"active-model"}, roots=roots)
            self.assertEqual(runs, [gone])
            moved = model_evidence.move_evidence_runs(runs, roots=roots)
            target = benchmarks / "removed/llm/bench/unreviewed/2026-01-01/111"
            self.assertEqual(moved, [(gone, target)])
            self.assertTrue((target / "artifacts/report.json").is_file())
            self.assertFalse(gone.exists())
            self.assertTrue(comparative.exists())
            self.assertTrue(active_only.exists())
            self.assertTrue(already.exists())

    def test_evidence_target_refuses_to_overwrite_a_run_already_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            benchmarks = Path(folder) / "benchmarks"
            run = self._evidence_run(benchmarks, "llm/bench/unreviewed/2026-01-01/111", '{"model": "gone-model"}')
            existing = self._evidence_run(
                benchmarks, "removed/llm/bench/unreviewed/2026-01-01/111", '{"model": "gone-model"}'
            )
            roots = (benchmarks,)
            self.assertEqual(model_evidence.move_evidence_runs([run], roots=roots), [])
            self.assertTrue(run.exists())
            self.assertTrue(existing.exists())

    def test_a_model_resolves_by_bare_filename_and_stem(self):
        self.assertEqual(
            model_admin._model_for("glimmer-1.5-30b").label, "llm/coding_models/Muse-Glimmer-1.5-30B-UD-IQ3_XXS.gguf"
        )
        self.assertEqual(
            model_admin._model_for("Muse-Glimmer-1.5-30B-UD-IQ3_XXS.gguf").label,
            "llm/coding_models/Muse-Glimmer-1.5-30B-UD-IQ3_XXS.gguf",
        )

    def test_mention_needles_include_the_enum_member_and_stem(self):
        model = model_admin._model_for("llm/coding_models/Muse-Glimmer-1.5-30B-UD-IQ3_XXS.gguf")
        needles = model_admin_support._mention_needles(model)
        self.assertIn("LLM_CODING_MODELS_MUSE_GLIMMER_1_5_30B_UD_IQ3_XXS_GGUF", needles)
        self.assertIn("Muse-Glimmer-1.5-30B-UD-IQ3_XXS", needles)

    def test_remove_retire_profiles_dry_run_prints_the_move_and_writes_nothing(self):
        model = model_admin._model_for(self.label)
        before = model_admin.PROFILES_PATH.read_text(encoding="utf-8")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            model_admin._command_remove(model, apply=False, retire_profiles=True)
        text = output.getvalue()
        self.assertIn("profiles", text)
        self.assertIn("qwen4", text)
        self.assertIn("retired/profiles.py", text)
        self.assertIn("retired/", text)
        self.assertEqual(model_admin.PROFILES_PATH.read_text(encoding="utf-8"), before)

    def test_apply_removal_creates_a_missing_retired_profiles_record(self):
        model = model_admin._model_for(self.label)
        retirement = model_admin.ProfileRetirement(
            ("qwen4",), ("BASE",), {"qwen4": {"model": model.label, "ini": "qwen4.ini"}}, (), (), "updated"
        )
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            retired = root / "retired" / "profiles.py"
            catalog_file = root / "catalog.json"
            catalog.save_catalog([catalog.entry_dict(model)], catalog_file)
            seams = model_admin.AdminSeams(
                catalog_path=catalog_file,
                ids_path=root / "ids.py",
                entry_home=lambda _label: catalog_file,
                backup_file=lambda *_args: None,
                move_to_trash=lambda *_args: None,
                write_ids=lambda: None,
                retired_profiles_path=retired,
            )
            with contextlib.redirect_stdout(io.StringIO()):
                model_admin._apply_removal(model, [], [], "stamp", retirement, seams=seams)
            text = retired.read_text(encoding="utf-8")
            self.assertIn("PROFILES: dict[str, dict[str, object]] = {}", text)
            self.assertIn("PROFILES.update(", text)
            self.assertIn("'qwen4'", text)
