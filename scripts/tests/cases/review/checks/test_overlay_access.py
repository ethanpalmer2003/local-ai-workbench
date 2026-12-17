"""Overlay paths resolve in one module. A direct read anywhere else is a finding."""

import json
import unittest
from pathlib import Path

from scripts.review.checks import overlay_access
from scripts.tests.shared.paths import CasePaths


class OverlayAccessTests(unittest.TestCase):
    def _scan(self, relative: str, text: str) -> list[str]:
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            return overlay_access._issues(root, [Path(relative)])

    def test_owner_terms_follow_new_overlay_environment_and_path_handles(self):
        source = (
            "import os\n"
            "from scripts.config import project_config as cfg\n"
            "def overlay():\n"
            "    value = os.environ.get('AI_OVERLAY_NEW') or os.environ['AI_OVERLAY_EXTRA']\n"
            "    return value or cfg.OVERLAY_NEW_DIR\n"
        )
        self.assertEqual(
            overlay_access._owner_terms_from_text(source),
            (("AI_OVERLAY_EXTRA", "AI_OVERLAY_NEW"), (".OVERLAY_NEW_DIR",)),
        )

    def test_live_owner_terms_include_the_current_overlay_handles(self):
        env_reads, attribute_reads = overlay_access._owner_terms()
        self.assertEqual(env_reads, ("AI_LOCAL_OVERLAY_DIR", "AI_VOICES_DIR"))
        self.assertEqual(attribute_reads, (".LOCAL_OVERLAY_DIR", ".VOICES_DIR"))

    def test_direct_environment_read_is_reported(self):
        found = self._scan("scripts/launchers/example.py", 'root = os.environ.get("AI_LOCAL_OVERLAY_DIR")\n')
        self.assertEqual(len(found), 1)
        self.assertIn("AI_LOCAL_OVERLAY_DIR", found[0])

    def test_direct_project_path_read_is_reported(self):
        found = self._scan("scripts/download/example.py", "path = project_cfg.VOICES_DIR\n")
        self.assertEqual(len(found), 1)
        self.assertIn(".VOICES_DIR", found[0])

    def test_owner_module_and_declarations_are_exempt(self):
        self.assertEqual(self._scan("scripts/config/local_overlay.py", 'os.environ["AI_VOICES_DIR"]\n'), [])
        self.assertEqual(self._scan("scripts/config/project_config.py", "LOCAL_OVERLAY_DIR = DATA_DIR\n"), [])

    def test_workflow_local_image_name_is_reported(self):
        found = self._scan(
            "scripts/config/comfyui/workflow.json",
            '{"nodes": [{"type": "LoadImage", "widgets_values_named": {"image": "private.jpg"}}]}',
        )
        self.assertEqual(len(found), 1)
        self.assertIn("private.jpg", found[0])

    def test_workflow_placeholder_image_is_allowed(self):
        workflow = {
            "nodes": [
                {
                    "type": "LoadImage",
                    "widgets_values": [overlay_access.PLACEHOLDER_IMAGE, "image"],
                    "widgets_values_named": {"image": overlay_access.PLACEHOLDER_IMAGE},
                }
            ]
        }
        self.assertEqual(self._scan("scripts/config/comfyui/workflow.json", json.dumps(workflow)), [])

    def test_workflow_positional_placeholder_mismatch_is_reported(self):
        workflow = {
            "nodes": [
                {
                    "type": "LoadImage",
                    "widgets_values": ["private.jpg", "image"],
                    "widgets_values_named": {"image": overlay_access.PLACEHOLDER_IMAGE},
                }
            ]
        }
        found = self._scan("scripts/config/comfyui/workflow.json", json.dumps(workflow))
        self.assertEqual(len(found), 1)
        self.assertIn("private.jpg", found[0])

    def test_batch_env_read_is_reported(self):
        found = self._scan("bat/example.bat", "set X=%AI_LOCAL_OVERLAY_DIR%\n")
        self.assertEqual(len(found), 1)
        self.assertIn("AI_LOCAL_OVERLAY_DIR", found[0])

    def test_yaml_env_read_is_reported(self):
        found = self._scan("scripts/config/example.yaml", "root: AI_VOICES_DIR\n")
        self.assertEqual(len(found), 1)
        self.assertIn("AI_VOICES_DIR", found[0])

    def test_workflow_real_prompt_is_reported(self):
        found = self._scan(
            "scripts/config/comfyui/workflow.json",
            '{"nodes": [{"type": "CLIPTextEncode", "widgets_values_named": {"text": "a sunset"}}]}',
        )
        self.assertEqual(len(found), 1)
        self.assertIn("real prompt", found[0])

    def test_workflow_empty_prompt_is_allowed(self):
        self.assertEqual(
            self._scan(
                "scripts/config/comfyui/workflow.json",
                '{"nodes": [{"type": "LocalLTXCachedTextEncode", "widgets_values_named": {"text": ""}}]}',
            ),
            [],
        )

    def test_tracked_prompt_literal_is_reported(self):
        found = self._scan("scripts/launchers/example.py", 'prompt = "hello there"\n')
        self.assertEqual(len(found), 1)
        self.assertIn("tracked literal", found[0])

    def test_overlay_derived_prompt_is_allowed(self):
        self.assertEqual(
            self._scan("scripts/launchers/example.py", 'prompt = local_overlay.setting("x.prompt", "")\n'), []
        )

    def test_jinja_default_system_message_is_reported(self):
        found = self._scan(
            "scripts/config/koboldcpp/chat_template.jinja", "{%- set default_system_message = 'You are helpful.' %}\n"
        )
        self.assertEqual(len(found), 1)
        self.assertIn("default system prompt", found[0])

    def test_jinja_empty_default_system_message_is_allowed(self):
        self.assertEqual(
            self._scan("scripts/config/koboldcpp/chat_template.jinja", "{%- set default_system_message = '' %}\n"), []
        )

    def test_other_file_types_are_ignored(self):
        self.assertEqual(self._scan("scripts/config/notes.md", "AI_LOCAL_OVERLAY_DIR and data/local_overlay\n"), [])


if __name__ == "__main__":
    unittest.main()
