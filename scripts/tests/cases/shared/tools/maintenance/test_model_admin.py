import contextlib
import hashlib
import io
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import ANY, patch

from scripts.config import project_config as project_cfg
from scripts.config.llamacpp.profiles import LLMProfile
from scripts.config.models import api as model_cfg
from scripts.config.models.types import ModelDownload
from scripts.tests.shared.paths import CasePaths
from scripts.tools.maintenance import model_admin, model_evidence


class ModelAdminTests(unittest.TestCase):
    inkling = "llamacpp/unsloth_Inkling-2-Mini-UD-IQ3_XXS"

    def test_where_finds_catalog_and_profile_references(self):
        model = model_admin.model_for(self.inkling)
        refs, warnings = model_admin.references(model)
        sources = {ref.source for ref in refs}
        self.assertTrue(any(source.startswith("download catalog:") for source in sources))
        self.assertTrue(any(source.startswith("LLAMACPP_PROFILES[") for source in sources))
        self.assertEqual(warnings, [])
        self.assertTrue(model_admin.mentions(model))

    def test_catalog_entry_lives_in_json_and_generated_ids(self):
        """ids.py covers the tracked catalog. MODELS also merges the local overlay."""
        model = model_admin.model_for(self.inkling)
        self.assertEqual(model.category, "llm-coding")
        self.assertEqual(model_admin.catalog.CATALOG_PATH.name, "catalog.json")
        self.assertIn(self.inkling, model_admin.entry_json(model))
        self.assertNotIn("in_use", model_admin.entry_json(model))
        self.assertTrue(model_admin.catalog.ids_match())
        public = model_admin.catalog.load_catalog(overlay=False)
        self.assertEqual({str(item) for item in model_cfg.ModelId}, {item.label for item in public})
        self.assertTrue({item.label for item in public} <= {item.label for item in model_cfg.MODELS})

    def test_temp_catalog_round_trip_keeps_paths_and_ids(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            catalog_path = root / "catalog.json"
            ids_path = root / "ids.py"
            entries = [model_admin.catalog.entry_dict(model_admin.model_for(self.inkling))]
            model_admin.catalog.save_catalog(entries, catalog_path)
            models = model_admin.catalog.load_catalog(catalog_path)
            self.assertEqual([model.label for model in models], [self.inkling])
            model_admin.catalog.write_ids(models, ids_path)
            self.assertTrue(model_admin.catalog.ids_match(models, ids_path))

    def test_strip_references_removes_only_standalone_lines(self):
        model = model_admin.model_for(self.inkling)
        with CasePaths(__file__).temporary_directory() as folder:
            source = Path(folder) / "labels.py"
            source.write_text(
                f'LABELS = (\n    "{model.label}",\n    "keep-{model.label}-suffix",\n)\n', encoding="utf-8"
            )
            with patch.object(model_admin, "rewrite_files", return_value=[source]):
                changed, leftovers = model_admin.strip_references(model, False, False)
            self.assertEqual(len(changed), 1)
            self.assertNotIn(f'"{model.label}"', changed[0][1])
            self.assertEqual(len(leftovers), 1)
            self.assertIn("keep-", leftovers[0])

    def test_strip_references_prunes_metadata_rows_that_become_empty(self):
        model = model_admin.model_for(self.inkling)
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
            with (
                patch.object(model_admin, "rewrite_files", return_value=[languages, quality]),
                patch.object(model_admin.catalog, "CATALOG_PATH", root / "catalog.json"),
            ):
                changed, leftovers = model_admin.strip_references(model, True, False)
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
        model = model_admin.model_for(self.inkling)
        with CasePaths(__file__).temporary_directory() as folder:
            source = Path(folder) / "labels.py"
            source.write_text(f'LABELS = (\n    "{model.label}",\n)\n', encoding="utf-8")
            with patch.object(model_admin, "rewrite_files", return_value=[source]):
                changed, leftovers = model_admin.strip_references(model, False, False, {source: 2})
            self.assertEqual(changed, [])
            self.assertEqual(len(leftovers), 1)
            self.assertIn("expected to remove 2", leftovers[0])

    def test_remove_with_a_target_uses_replacement(self):
        model = model_admin.model_for(self.inkling)
        with patch.object(model_admin, "command_replace", return_value=0) as replace:
            self.assertEqual(model_admin.command_remove(model, apply=False, to="llamacpp/gemma-4-E4B-it-IQ4_XS"), 0)
        replace.assert_called_once()

    def test_remove_refuses_a_referenced_model_without_moving_it(self):
        model = model_admin.model_for(self.inkling)
        if not model.path.is_file():
            self.skipTest("this model's weights are not installed in this checkout")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(model_admin.command_remove(model, apply=False), 1)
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
                self.assertEqual(model_admin.command_remove(model, apply=False), 0)
            self.assertTrue(source.is_file())
            self.assertIn("[NEXT] --apply", output.getvalue())
            self.assertIn("trash", output.getvalue())

    def test_trash_target_stays_under_project_trash(self):
        installed = project_cfg.HF_HOME_DIR / "models/example.gguf"
        target = model_admin.trash_target(installed, "stamp")
        self.assertIn("trash", target.parts)
        self.assertIn("model_admin", target.parts)

    def test_path_matches_split_gguf_parts(self):
        base = project_cfg.DATA_DIR / "models/foo-00001-of-00003.gguf"
        part = project_cfg.DATA_DIR / "models/foo-00002-of-00003.gguf"
        self.assertTrue(model_admin.path_matches(part, base))
        self.assertFalse(model_admin.path_matches(project_cfg.DATA_DIR / "models/bar.gguf", base))

    def test_remove_apply_edits_catalog_and_moves_weights(self):
        model = model_admin.model_for(self.inkling)
        entry = model_admin.catalog.entry_dict(model)
        with CasePaths(__file__).temporary_directory() as folder:
            source = Path(folder) / "weights.gguf"
            source.write_bytes(b"weights")
            with (
                patch.object(model_admin, "references", return_value=([], [])),
                patch.object(model_admin, "mentions", return_value=[]),
                patch.object(model_admin, "installed_files", return_value=[source]),
                patch.object(model_admin.catalog, "load_entries", return_value=[entry]),
                patch.object(model_admin.catalog, "save_catalog") as save,
                patch.object(model_admin.catalog, "write_ids") as ids,
                patch.object(model_admin, "backup_file"),
                patch.object(model_admin, "move_to_trash") as move,
                patch.object(model_admin, "find_evidence_runs", return_value=[]),
                patch.object(model_admin, "run_model_sync", return_value=0),
            ):
                self.assertEqual(model_admin.command_remove(model, apply=True), 0)
        save.assert_called_once_with([])
        ids.assert_called_once()
        move.assert_called_once_with(source, ANY)

    def test_replace_apply_rewrites_active_references_and_retires_old(self):
        old = model_admin.model_for(self.inkling)
        new = model_admin.model_for("llamacpp/gemma-4-E4B-it-IQ4_XS")
        with CasePaths(__file__).temporary_directory() as folder:
            source = Path(folder) / "config.py"
            source.write_text(f'MODEL = "{old.label}"\n', encoding="utf-8")
            with (
                patch.object(model_admin, "references", return_value=([], [])),
                patch.object(model_admin, "mentions", return_value=[]),
                patch.object(model_admin, "rewrite_files", return_value=[source]),
                patch.object(model_admin, "installed_files", return_value=[]),
                patch.object(
                    model_admin.catalog,
                    "load_entries",
                    return_value=[model_admin.catalog.entry_dict(old), model_admin.catalog.entry_dict(new)],
                ),
                patch.object(model_admin.catalog, "save_catalog") as save,
                patch.object(model_admin.catalog, "write_ids") as ids,
                patch.object(model_admin, "backup_file"),
                patch.object(model_admin, "run_model_sync", return_value=0),
            ):
                self.assertEqual(
                    model_admin.command_replace(old, new, apply=True, include_docs=False, include_tests=False), 0
                )
            self.assertIn(new.label, source.read_text(encoding="utf-8"))
        save.assert_called_once_with([model_admin.catalog.entry_dict(new)])
        ids.assert_called_once()

    def test_replace_dry_run_prints_the_label_and_file_substitution(self):
        old = model_admin.model_for(self.inkling)
        new = model_admin.model_for("llamacpp/gemma-4-E4B-it-IQ4_XS")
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
        result = model_admin.subprocess.CompletedProcess([], 1, "[WARN] Unreferenced: private.bin\n", "")
        with patch.object(model_admin.subprocess, "run", return_value=result):
            self.assertEqual(model_admin.run_model_sync(), 0)

    def test_model_sync_failure_still_fails(self):
        result = model_admin.subprocess.CompletedProcess([], 1, "[FAIL] catalog mismatch\n", "")
        with patch.object(model_admin.subprocess, "run", return_value=result):
            self.assertEqual(model_admin.run_model_sync(), 1)


class DigestRecordingTests(unittest.TestCase):
    def _model(self, root: Path, label: str, content: bytes) -> ModelDownload:
        (root / "weights.gguf").write_bytes(content)
        return ModelDownload("a", label, "https://huggingface.co/o/r/blob/main/weights.gguf", "weights.gguf")

    def test_a_matching_file_records_the_hub_digest(self):
        digest = hashlib.sha256(b"weights").hexdigest()
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            model = self._model(root, "a/good", b"weights")
            with (
                patch.object(model_admin.huggingface_hub, "HfApi"),
                patch.object(model_admin.model_cfg, "MODELS", (model,)),
                patch.object(model_admin.project_cfg, "DATA_DIR", root),
                patch.object(model_admin.updates, "upstream_digest", return_value=digest),
                patch.object(model_admin.catalog, "entry_home", return_value=root / "catalog.json"),
                patch.object(model_admin.catalog, "load_entries", return_value=[{"label": "a/good"}]),
                patch.object(model_admin.catalog, "save_catalog") as save,
                patch.object(model_admin.catalog, "write_ids"),
                patch.object(model_admin, "backup_file"),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(model_admin.command_digests(apply=True), 0)
        self.assertEqual(save.call_args.args[0][0]["sha256"], digest)

    def test_a_file_that_does_not_match_is_reported_and_not_recorded(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            model = self._model(root, "a/drifted", b"other")
            with (
                patch.object(model_admin.huggingface_hub, "HfApi"),
                patch.object(model_admin.model_cfg, "MODELS", (model,)),
                patch.object(model_admin.project_cfg, "DATA_DIR", root),
                patch.object(model_admin.updates, "upstream_digest", return_value="0" * 64),
                patch.object(model_admin.catalog, "save_catalog") as save,
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(model_admin.command_digests(apply=True), 1)
        save.assert_not_called()
        self.assertIn("MISMATCH", output.getvalue())

    def test_a_dry_run_writes_nothing(self):
        digest = hashlib.sha256(b"weights").hexdigest()
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            model = self._model(root, "a/good", b"weights")
            with (
                patch.object(model_admin.huggingface_hub, "HfApi"),
                patch.object(model_admin.model_cfg, "MODELS", (model,)),
                patch.object(model_admin.project_cfg, "DATA_DIR", root),
                patch.object(model_admin.updates, "upstream_digest", return_value=digest),
                patch.object(model_admin.catalog, "upsert_entry") as upsert,
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(model_admin.command_digests(apply=False), 0)
        upsert.assert_not_called()
        self.assertIn("[NEXT] --apply", output.getvalue())


class ProfileRetirementTests(unittest.TestCase):
    label = ModelAdminTests.inkling

    def _profiles(self) -> dict[str, LLMProfile]:
        return {
            "inkling": LLMProfile(model=self.label, ini="inkling-q3.ini", extra_args={"ctx-size": "32768"}),
            "other": LLMProfile(model="llamacpp/gemma-4-E4B-it-IQ4_XS", ini="gemma.ini"),
        }

    def _text(self) -> str:
        return (
            "# - a comment over the base\n"
            f'BASE = model_base("{self.label}", "inkling-q3.ini")\n'
            'P32 = with_extra(BASE, **{"ctx-size": "32768"})\n'
            'OTHER = model_base("llamacpp/gemma-4-E4B-it-IQ4_XS", "gemma.ini")\n'
            'LLAMACPP_PROFILES = {"inkling": P32, "other": OTHER}\n'
            "def helper():\n"
            "    return BASE\n"
        )

    def test_plan_removes_matching_assignments_and_reports_helpers(self):
        model = model_admin.model_for(self.label)
        plan = model_admin.retirement_plan(model, self._text(), self._profiles())
        self.assertEqual(plan.names, ("inkling",))
        self.assertEqual(plan.removed, ("BASE", "P32"))
        self.assertNotIn("P32 = ", plan.updated_text)
        self.assertIn("OTHER", plan.updated_text)
        self.assertIn('"other": OTHER', plan.updated_text)
        self.assertEqual(plan.entries["inkling"]["ini"], "inkling-q3.ini")
        self.assertEqual(plan.inis, ("inkling-q3.ini",))
        self.assertEqual(plan.leftovers, ("helper function helper still references BASE",))

    def test_no_matching_profile_is_a_noop(self):
        model = model_admin.model_for(self.label)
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
            with patch.object(model_evidence, "EVIDENCE_ROOTS", (benchmarks, tests)):
                runs = model_evidence.find_evidence_runs({"gone-model"}, {"active-model"})
                self.assertEqual(runs, [gone])
                moved = model_evidence.move_evidence_runs(runs)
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
            with patch.object(model_evidence, "EVIDENCE_ROOTS", (benchmarks,)):
                self.assertEqual(model_evidence.move_evidence_runs([run]), [])
            self.assertTrue(run.exists())
            self.assertTrue(existing.exists())

    def test_remove_retire_profiles_dry_run_prints_the_move_and_writes_nothing(self):
        model = model_admin.model_for(self.label)
        before = model_admin.PROFILES_PATH.read_text(encoding="utf-8")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            model_admin.command_remove(model, apply=False, retire_profiles=True)
        text = output.getvalue()
        self.assertIn("profiles", text)
        self.assertIn("inkling", text)
        self.assertIn("retired/profiles.py", text)
        self.assertIn("inkling-q3.ini", text)
        self.assertIn("retired/", text)
        self.assertEqual(model_admin.PROFILES_PATH.read_text(encoding="utf-8"), before)
