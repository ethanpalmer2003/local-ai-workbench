"""The config facade audit: alias resolution and the repo invariant."""

import ast
import unittest

from scripts.review.audit import config_facade


class ConfigFacadeTests(unittest.TestCase):
    def test_alias_forms_all_resolve(self):
        tree = ast.parse(
            "from scripts.launchers import launcher_config as cfg\n"
            "from scripts.launchers.launcher_config import WORKBENCH\n"
            "import scripts.launchers.launcher_config as direct\n"
            "cfg.WORKBENCH\n"
            "direct.WORKBENCH\n"
            "WORKBENCH\n"
        )
        self.assertEqual(config_facade.bound_names(tree), {"cfg", "direct", "launcher_config"})
        self.assertEqual(config_facade.references(tree), {"WORKBENCH"})

    def test_the_shipped_facade_has_no_dead_entry(self):
        self.assertEqual(config_facade.unused_exports(), [])


if __name__ == "__main__":
    unittest.main()
