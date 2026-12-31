"""Specific-regression gate rejects literal path and identity pins against production config."""

import io
import unittest
from contextlib import redirect_stdout

from scripts.review.audit import specific_regressions


class SpecificRegressionTests(unittest.TestCase):
    def test_a_literal_install_path_pin_is_reported(self):
        source = (
            "from scripts.config import project_config as project_cfg\n"
            "class T:\n"
            "    def test_path(self):\n"
            "        self.assertEqual(project_cfg.framework_install_dir('tool'), project_cfg.FRAMEWORK_DIR / 'demo')\n"
        )
        found = specific_regressions._findings_for("test_x.py", source)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].test, "test_path")

    def test_a_literal_membership_pin_in_builds_is_reported(self):
        source = (
            "from scripts.config import launcher_base as base_cfg\n"
            "class T:\n"
            "    def test_builds(self):\n"
            "        self.assertNotIn('vulkan-1.1.0', base_cfg.LLAMACPP_BUILDS)\n"
        )
        self.assertEqual(len(specific_regressions._findings_for("test_x.py", source)), 1)

    def test_a_behavior_assertion_without_config_is_not_reported(self):
        source = "class T:\n    def test_value(self):\n        self.assertEqual(compute('demo'), 'demo')\n"
        self.assertEqual(specific_regressions._findings_for("test_x.py", source), [])

    def test_a_general_rule_compare_against_config_is_not_reported(self):
        source = (
            "from scripts.config import project_config as project_cfg\n"
            "class T:\n"
            "    def test_rule(self):\n"
            "        for tool in cfg.TOOLS:\n"
            "            self.assertEqual(project_cfg.framework_install_dir(tool.name), tool.install_dir)\n"
        )
        self.assertEqual(specific_regressions._findings_for("test_x.py", source), [])

    def test_framework_catalog_is_a_config_module(self):
        self.assertTrue(specific_regressions._is_config_module("scripts.download.frameworks.framework_catalog"))

    def test_main_fails_on_a_finding_and_passes_clean(self):
        stream = io.StringIO()
        with redirect_stdout(stream):
            status = specific_regressions.main([], scan=lambda: ["test_x.py:3: test_path pins x"])
        self.assertEqual(status, 1)
        self.assertIn("[FAIL] Specific regressions", stream.getvalue())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(specific_regressions.main([], scan=lambda: []), 0)


if __name__ == "__main__":
    unittest.main()
