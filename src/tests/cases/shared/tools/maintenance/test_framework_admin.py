"""Framework admin plans component removal and rewrites only the mechanical owner files."""

import ast
import contextlib
import io
import unittest

from src.tools.maintenance import framework_admin


class FrameworkAdminTests(unittest.TestCase):
    def test_project_config_removes_component_entries_children_and_derived_constants(self):
        source = (
            "COMPONENTS = {\n"
            "    key: ComponentPaths(key)\n"
            "    for key in (\n"
            '        "speech/asr/demo",\n'
            '        "speech/asr/demo/child",\n'
            '        "speech/asr/other",\n'
            "    )\n"
            "}\n"
            "COMPONENTS.update(\n"
            "    {\n"
            '        "speech/asr/demo": ComponentPaths("speech/asr/demo", framework_override="demo"),\n'
            '        "speech/asr/other": ComponentPaths("speech/asr/other"),\n'
            "    }\n"
            ")\n"
            'MODEL_DISCOVERY_SUBDIRS = {"speech/asr/demo": "models", "speech/asr/other": "models"}\n'
            'DEMO_APP_DIR = component("speech/asr/demo").framework_dir / "app"\n'
            'DEMO_CHILD_DIR = DEMO_APP_DIR / "child"\n'
            'OTHER_DIR = component("speech/asr/other").framework_dir\n'
        )
        updated = framework_admin._strip_project_config(source, "speech/asr/demo")
        ast.parse(updated)
        self.assertNotIn("speech/asr/demo", updated)
        self.assertNotIn("DEMO_APP_DIR", updated)
        self.assertNotIn("DEMO_CHILD_DIR", updated)
        self.assertIn('"speech/asr/other"', updated)
        self.assertIn('MODEL_DISCOVERY_SUBDIRS = {"speech/asr/other": "models"}', updated)
        self.assertIn('OTHER_DIR = component("speech/asr/other").framework_dir', updated)

    def test_updater_tool_entries_and_catalog_hooks_are_removed_without_touching_others(self):
        tools_source = (
            "TOOLS = [\n"
            "    ToolSpec(\n"
            '        "speech/asr/demo/installer",\n'
            '        "demo.exe",\n'
            "    ),\n"
            '    ToolSpec("speech/asr/other", "other.exe"),\n'
            "]\n"
        )
        updated, leftovers = framework_admin._strip_updater_tools(
            tools_source, "speech/asr/demo", {"speech/asr/demo/installer"}
        )
        self.assertEqual(leftovers, [])
        ast.parse(updated)
        self.assertNotIn("speech/asr/demo/installer", updated)
        self.assertIn('ToolSpec("speech/asr/other", "other.exe")', updated)
        hooks = (
            'update_shared.POST_INSTALLERS["speech/asr/demo/installer"] = install_demo\n'
            'update_shared.POST_INSTALLERS["speech/asr/other/installer"] = install_other\n'
        )
        stripped = framework_admin._strip_catalog_hooks(hooks, "speech/asr/demo", {"speech/asr/demo/installer"})
        ast.parse(stripped)
        self.assertNotIn("speech/asr/demo", stripped)
        self.assertIn("speech/asr/other/installer", stripped)

    def test_retire_refuses_to_duplicate_llm_engine_state(self):
        from types import SimpleNamespace

        framework = SimpleNamespace(key="loom", tools=("loom/sdk",))
        with self.assertRaisesRegex(ValueError, "inference_engines.yaml"):
            framework_admin._retire_edits(framework, ["loom/sdk"], "paused")

    def test_where_and_remove_dry_run_leave_the_tree_unchanged(self):
        model_before = framework_admin.project_cfg.BASE_DIR.joinpath("src/config/project_config.py").read_text(
            encoding="utf-8"
        )
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(framework_admin.main(["where", "speech/asr/nemo-speechcpp"], tracked=lambda: []), 0)
            self.assertEqual(framework_admin.main(["remove", "speech/asr/nemo-speechcpp"]), 0)
        text = output.getvalue()
        self.assertIn("Component: speech/asr/nemo-speechcpp", text)
        self.assertIn("--apply", text)
        self.assertEqual(
            framework_admin.project_cfg.BASE_DIR.joinpath("src/config/project_config.py").read_text(encoding="utf-8"),
            model_before,
        )


if __name__ == "__main__":
    unittest.main()
