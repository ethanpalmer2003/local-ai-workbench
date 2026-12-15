"""Parsed JSON fails on container access until an isinstance check narrows it."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.config import project_config as project_cfg
from scripts.review.checks import json_boundaries, source_findings


def sample(source: str) -> Path:
    folder = Path(tempfile.mkdtemp())
    path = folder / "sample.py"
    path.write_text("import json\n\n" + source, encoding="utf-8")
    return path


class JsonBoundaryTests(unittest.TestCase):
    def test_a_chained_mapping_access_is_reported(self):
        path = sample('payload = json.loads("{}").get("x")\n')
        self.assertEqual(len(json_boundaries._json_boundaries(path)), 1)

    def test_a_chained_response_access_is_reported(self):
        path = sample('value = response.json()["x"]\n')
        self.assertEqual(len(json_boundaries._json_boundaries(path)), 1)

    def test_an_unguarded_method_call_is_reported(self):
        path = sample('payload = json.loads("{}")\nvalue = payload.get("x")\n')
        self.assertEqual(len(json_boundaries._json_boundaries(path)), 1)

    def test_an_isinstance_guard_before_access_is_allowed(self):
        path = sample(
            'payload = json.loads("{}")\nif not isinstance(payload, dict):\n    raise ValueError("object")\nvalue = payload.get("x")\n'
        )
        self.assertEqual(json_boundaries._json_boundaries(path), [])

    def test_an_isinstance_guard_after_access_does_not_excuse_it(self):
        path = sample(
            'payload = json.loads("{}")\nvalue = payload.get("x")\nif not isinstance(payload, dict):\n    raise ValueError("object")\n'
        )
        self.assertEqual(len(json_boundaries._json_boundaries(path)), 1)

    def test_an_unguarded_list_iteration_is_reported(self):
        path = sample('items = json.loads("[]")\nfor item in items:\n    pass\n')
        self.assertEqual(len(json_boundaries._json_boundaries(path)), 1)

    def test_a_guarded_list_iteration_is_allowed(self):
        path = sample('items = json.loads("[]")\nif isinstance(items, list):\n    for item in items:\n        pass\n')
        self.assertEqual(json_boundaries._json_boundaries(path), [])

    def test_an_awaited_response_is_tracked(self):
        path = sample('async def load(response):\n    value = await response.json()\n    return value["id"]\n')
        self.assertEqual(len(json_boundaries._json_boundaries(path)), 1)

    def test_a_conditional_parse_is_tracked(self):
        path = sample(
            'def load(path, ready):\n    data = json.loads(path.read_text()) if ready else {}\n    return data.get("x")\n'
        )
        self.assertEqual(len(json_boundaries._json_boundaries(path)), 1)

    def test_the_tests_tree_is_exempt(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            case = root / "scripts" / "tests" / "cases" / "sample.py"
            case.parent.mkdir(parents=True)
            case.write_text('value = json.loads("{}").get("x")\n', encoding="utf-8")
            with (
                patch.object(project_cfg, "BASE_DIR", root),
                patch.object(source_findings, "maintained_files", return_value=[case]),
            ):
                self.assertEqual(json_boundaries._findings(), [])

    def test_a_code_file_under_the_root_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            case = root / "scripts" / "sample.py"
            case.parent.mkdir(parents=True)
            case.write_text('import json\n\nvalue = json.loads("{}").get("x")\n', encoding="utf-8")
            with (
                patch.object(project_cfg, "BASE_DIR", root),
                patch.object(source_findings, "maintained_files", return_value=[case]),
            ):
                self.assertEqual(len(json_boundaries._findings()), 1)


if __name__ == "__main__":
    unittest.main()
