"""Framework admin plans component removal and rewrites only the mechanical owner files."""

import ast
import contextlib
import io
import unittest
from unittest.mock import patch

from scripts.tools.maintenance import framework_admin


class FrameworkAdminTests(unittest.TestCase):
    def test_project_config_removes_component_entries_children_and_derived_constants(self):
        source = (
            "COMPONENTS = {\n"
            "    key: ComponentPaths(key)\n"
            "    for key in (\n"
            '        "asr/demo",\n'
            '        "asr/demo/child",\n'
            '        "asr/other",\n'
            "    )\n"
            "}\n"
            "COMPONENTS.update(\n"
            "    {\n"
            '        "asr/demo": ComponentPaths("asr/demo", framework_override="demo"),\n'
            '        "asr/other": ComponentPaths("asr/other"),\n'
            "    }\n"
            ")\n"
            'MODEL_DISCOVERY_SUBDIRS = {"asr/demo": "models", "asr/other": "models"}\n'
            'DEMO_APP_DIR = component("asr/demo").framework_dir / "app"\n'
            'DEMO_CHILD_DIR = DEMO_APP_DIR / "child"\n'
            'OTHER_DIR = component("asr/other").framework_dir\n'
        )
        updated = framework_admin._strip_project_config(source, "asr/demo")
        ast.parse(updated)
        self.assertNotIn("asr/demo", updated)
        self.assertNotIn("DEMO_APP_DIR", updated)
        self.assertNotIn("DEMO_CHILD_DIR", updated)
        self.assertIn('"asr/other"', updated)
        self.assertIn('MODEL_DISCOVERY_SUBDIRS = {"asr/other": "models"}', updated)
        self.assertIn('OTHER_DIR = component("asr/other").framework_dir', updated)

    def test_updater_tool_entries_and_catalog_hooks_are_removed_without_touching_others(self):
        tools_source = (
            "TOOLS = [\n"
            "    ToolSpec(\n"
            '        "asr/demo/installer",\n'
            '        "demo.exe",\n'
            "    ),\n"
            '    ToolSpec("asr/other", "other.exe"),\n'
            "]\n"
        )
        updated, leftovers = framework_admin._strip_updater_tools(tools_source, "asr/demo", {"asr/demo/installer"})
        self.assertEqual(leftovers, [])
        ast.parse(updated)
        self.assertNotIn("asr/demo/installer", updated)
        self.assertIn('ToolSpec("asr/other", "other.exe")', updated)
        hooks = (
            'update_shared.POST_INSTALLERS["asr/demo/installer"] = install_demo\n'
            'update_shared.POST_INSTALLERS["asr/other/installer"] = install_other\n'
        )
        stripped = framework_admin._strip_catalog_hooks(hooks, "asr/demo", {"asr/demo/installer"})
        ast.parse(stripped)
        self.assertNotIn("asr/demo", stripped)
        self.assertIn("asr/other/installer", stripped)

    def test_where_and_remove_dry_run_leave_the_tree_unchanged(self):
        model_before = framework_admin.project_cfg.BASE_DIR.joinpath("scripts/config/project_config.py").read_text(
            encoding="utf-8"
        )
        output = io.StringIO()
        with (
            patch.object(framework_admin.file_sets, "tracked_files", return_value=[]),
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(framework_admin.main(["where", "asr/nemo-speechcpp"]), 0)
            self.assertEqual(framework_admin.main(["remove", "asr/nemo-speechcpp"]), 0)
        text = output.getvalue()
        self.assertIn("Component: asr/nemo-speechcpp", text)
        self.assertIn("--apply", text)
        self.assertEqual(
            framework_admin.project_cfg.BASE_DIR.joinpath("scripts/config/project_config.py").read_text(
                encoding="utf-8"
            ),
            model_before,
        )


if __name__ == "__main__":
    unittest.main()
