"""YAML scalars stay plain, double quotes appear only where syntax requires them."""

import unittest

from scripts.review.audit.windows import yaml_style


class YamlStyleTests(unittest.TestCase):
    def test_plain_scalars_pass(self):
        self.assertEqual(yaml_style._scan("config.yaml", "key: value\nlist:\n  - one\n  - two\n"), [])

    def test_single_quotes_fail(self):
        self.assertEqual(yaml_style._scan("config.yaml", "key: 'value'\n"), [(1, "single-quoted scalar")])

    def test_unnecessary_double_quotes_fail(self):
        self.assertEqual(yaml_style._scan("config.yaml", 'key: "value"\n'), [(1, "unnecessary double quotes")])

    def test_required_double_quotes_pass(self):
        text = 'pattern: "**/*.md"\ncount: "2"\nday: "2026-11-21"\n"": empty key\nname: "@local/tool"\n'
        self.assertEqual(yaml_style._scan("config.yaml", text), [])

    def test_yml_extension_fails_outside_tool_owned_names(self):
        self.assertEqual(yaml_style._scan("config.yml", "key: value\n"), [(1, "yml extension; use .yaml")])
        self.assertEqual(yaml_style._scan(".qmd/index.yml", "key: value\n"), [(1, "yml extension; use .yaml")])
        self.assertEqual(yaml_style._scan("harness/auto-rag/cordis.patch.yml", "key: value\n"), [])

    def test_unparsable_yaml_is_reported(self):
        self.assertEqual(yaml_style._scan("config.yaml", "key: [unclosed\n"), [(1, "unparsable yaml")])


if __name__ == "__main__":
    unittest.main()
