"""The path check flags hand-spelled config paths and passes the owner and clean code."""

import tempfile
import unittest
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.review.registries import hardcoded_paths


class HardcodedPathTests(unittest.TestCase):
    def _findings(self, name: str, body: str) -> list[hardcoded_paths.Finding]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / name
            path.write_text(body, encoding="utf-8")
            return hardcoded_paths._findings([path])

    def test_a_joined_literal_naming_a_owned_tree_fails(self):
        found = self._findings("module.py", 'path = root / "state" / "logs"\n')
        self.assertEqual([item.line for item in found], [1])
        self.assertIn("state/logs", found[0].detail)

    def test_a_string_naming_an_owned_tree_fails_in_any_scanned_file(self):
        found = self._findings("comment.bat", "rem reports land under runs/tests/output\n")
        self.assertEqual(len(found), 1)

    def test_a_component_name_that_merely_contains_an_owned_tree_passes(self):
        found = self._findings("module.py", "A = 'download/frameworks/llamacpp/local-work'\n")
        self.assertEqual(found, [])

    def test_a_docstring_naming_a_path_fails_like_any_other_string(self):
        found = self._findings("module.py", '"""Writes under runs/state/generated; see the owner."""\nX = 1\n')
        self.assertEqual(len(found), 1)

    def test_a_docstring_that_names_the_owner_passes(self):
        found = self._findings("module.py", '"""Writes under the generated root; see project_config."""\nX = 1\n')
        self.assertEqual(found, [])

    def test_a_segmented_join_off_a_config_root_fails(self):
        found = self._findings("module.py", 'p = project_cfg.SCRIPTS_DIR / "review" / "registries" / "x.json"\n')
        self.assertEqual(len(found), 1)
        self.assertIn("segmented off a config root", found[0].detail)

    def test_one_segment_off_a_config_root_passes(self):
        self.assertEqual(self._findings("module.py", "p = project_cfg.SCRIPTS_DIR / 'review'\n"), [])

    def test_a_join_off_the_own_folder_passes(self):
        self.assertEqual(self._findings("module.py", 'p = Path(__file__).parent / "a" / "b"\n'), [])

    def test_every_segmented_join_is_reported(self):
        import ast

        text = 'a = project_cfg.SCRIPTS_DIR / "x" / "y"\nb = project_cfg.SCRIPTS_DIR / "x" / "z"\n'
        found = hardcoded_paths._segmented_lines("module.py", ast.parse(text), set())
        self.assertEqual([item.detail.split("'")[1] for item in found], ["x/y", "x/z"])

    def test_importing_the_constant_passes(self):
        self.assertEqual(self._findings("module.py", "path = project_cfg.STATE_DIR / 'logs'\n"), [])

    def test_the_owner_and_a_test_path_are_not_flagged_for_their_own_names(self):
        with tempfile.TemporaryDirectory() as folder:
            owner = Path(folder) / "project_config.py"
            owner.write_text('STATE_DIR = BASE_DIR / "scripts" / "state"\n', encoding="utf-8")
            found = hardcoded_paths._findings([owner])
        self.assertEqual(found, [])

    def test_a_machine_path_literal_in_code_fails(self):
        found = self._findings("guard.js", 'const ROOT = "C:/work/repo";\n')
        self.assertEqual([item.line for item in found], [1])
        self.assertIn("machine path", found[0].detail)

    def test_a_home_directory_literal_in_code_fails(self):
        home = Path.home().as_posix()
        found = self._findings("guard.ts", f'const home = "{home}/repo";\n')
        self.assertEqual(len(found), 1)

    def test_a_machine_path_in_prose_or_a_python_file_passes(self):
        self.assertEqual(self._findings("notes.md", "a scan of C:/work/repo is refused\n"), [])
        self.assertEqual(self._findings("module.py", 'DEFAULT = "C:/work/repo"\n'), [])

    def test_a_windows_spelled_owned_tree_fails(self):
        found = self._findings("module.py", 'A = r"\\frameworks\\llamacpp\\x.exe"\n')
        self.assertEqual([item.line for item in found], [1])

    def test_the_scan_policy_may_name_its_measured_heavy_trees(self):
        for relative in ("harness/policies/deep_scan.js", "harness/policies/heavy_trees.json"):
            self.assertEqual(hardcoded_paths._findings([project_cfg.BASE_DIR / relative]), [])

    def test_a_named_scenario_subject_is_exempt(self):
        subject = project_cfg.BASE_DIR / "scripts/tests/cases/shared/tools/test_trash_inventory.py"
        self.assertEqual(hardcoded_paths._findings([subject]), [])
        self.assertEqual(hardcoded_paths._findings([Path(__file__)]), [])

    def test_tool_configs_may_name_the_trees_they_exclude(self):
        for relative in ("pyproject.toml", ".pre-commit-config.yaml"):
            self.assertEqual(hardcoded_paths._findings([project_cfg.BASE_DIR / relative]), [])

    def test_the_comfyui_extra_paths_may_name_its_model_trees(self):
        path = project_cfg.BASE_DIR / "scripts/config/comfyui/extra_model_paths.yaml"
        self.assertEqual(hardcoded_paths._findings([path]), [])

    def test_the_strata_profile_may_name_its_model_paths(self):
        path = project_cfg.BASE_DIR / "scripts/config/strata/strata.json"
        self.assertEqual(hardcoded_paths._findings([path]), [])

    def test_a_js_fixture_may_spell_the_hostile_path_it_proves_is_refused(self):
        self.assertEqual(self._findings("guards.test.js", "const bad = 'C:/work/repo';\n"), [])


if __name__ == "__main__":
    unittest.main()
