"""Documentation duplicate check: chunking, filtering and finding shape. No model is started."""

import tempfile
import unittest
from pathlib import Path

import numpy as np

from src.config import project_config as project_cfg
from src.review.checks import similarity


class SimilarityUnitTests(unittest.TestCase):
    def _units(self, text: str) -> list[dict[str, object]]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "doc.md"
            path.write_text(text, encoding="utf-8")
            return similarity._units(path, "doc.md")

    def test_a_bullet_is_one_unit_and_a_heading_becomes_its_path(self):
        found = self._units("# Title\n\n## Section\n\n- The launcher runs without the overlay and still starts.\n")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["heading"], "Title / Section")
        self.assertEqual(found[0]["kind"], "bullet")

    def test_code_fences_and_tables_are_not_units(self):
        text = "# T\n\n```\n- short code line\n```\n\n| a | b |\n| --- | --- |\n| one | two |\n"
        self.assertEqual(self._units(text), [])

    def test_procedural_boilerplate_is_dropped(self):
        text = "# T\n\n- Approved execution: appcontainer false, administrator false.\n"
        self.assertEqual(self._units(text), [])

    def test_short_lines_are_dropped(self):
        self.assertEqual(self._units("# T\n\n- It stays off.\n"), [])

    def test_prose_is_split_into_sentences(self):
        text = (
            "# T\n\nThe launcher keeps every service starting without the overlay. "
            "A clone without it still starts every service that matters.\n"
        )
        self.assertEqual(len(self._units(text)), 2)


class SimilarityFindingTests(unittest.TestCase):
    def _units(self) -> list[dict[str, object]]:
        return [
            {"doc": "a.md", "heading": "A", "text": "alpha unit one carrying enough words", "kind": "bullet"},
            {"doc": "a.md", "heading": "A", "text": "alpha unit two carrying enough words", "kind": "bullet"},
            {"doc": "b.md", "heading": "B", "text": "beta unit one carrying enough words", "kind": "bullet"},
            {"doc": "b.md", "heading": "B", "text": "beta unit two carrying enough words", "kind": "bullet"},
        ]

    def test_two_matching_units_make_a_finding(self):
        found = similarity._findings([(0.95, 0, 2), (0.93, 1, 3)], self._units())
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["matches"], 2)

    def test_one_short_sentence_is_not_a_finding(self):
        self.assertEqual(similarity._findings([(0.95, 0, 2)], self._units()), [])

    def test_one_long_unit_is_a_finding(self):
        units = self._units()
        units[0]["text"] = "alpha " * 30
        units[2]["text"] = "beta " * 30
        self.assertEqual(len(similarity._findings([(0.95, 0, 2)], units)), 1)

    def test_one_pair_arriving_twice_is_still_one_matching_unit(self):
        self.assertEqual(similarity._findings([(0.95, 0, 2), (0.95, 0, 2)], self._units()), [])


class SimilarityNeighborTests(unittest.TestCase):
    def _vectors(self, count: int) -> np.ndarray:
        return np.tile(np.array([1.0, 0.0], dtype=np.float32), (count, 1))

    def test_a_pair_is_reported_once_however_many_rows_see_it(self):
        pairs = similarity._neighbors(self._vectors(30), 0.9, top=30)
        self.assertEqual(len(pairs), len({(left, right) for _, left, right in pairs}))
        self.assertEqual(len(pairs), 30 * 29 // 2)

    def test_fewer_units_than_the_neighbor_budget_still_reports(self):
        self.assertEqual(len(similarity._neighbors(self._vectors(5), 0.9)), 5 * 4 // 2)

    def test_a_single_unit_has_no_pairs(self):
        self.assertEqual(similarity._neighbors(self._vectors(1), 0.9), [])

    def test_a_unit_is_never_its_own_neighbor(self):
        self.assertTrue(all(left != right for _, left, right in similarity._neighbors(self._vectors(4), 0.9)))


class SimilarityCodeTests(unittest.TestCase):
    def _functions(self, source: str) -> list[dict[str, object]]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "module.py"
            path.write_text(source, encoding="utf-8")
            return similarity._functions(path, "module.py")

    def test_a_function_is_one_unit_and_a_stub_is_skipped(self):
        source = "def long_one(value):\n    total = sun = value + 1\n    return total + sun\n\ndef stub():\n    pass\n"
        found = self._functions(source)
        self.assertEqual([unit["heading"] for unit in found], ["long_one:1"])
        self.assertEqual(found[0]["doc"], "module.py")

    def test_two_methods_with_one_name_get_distinct_labels(self):
        source = (
            "class Left:\n"
            "    def scope(self, value):\n"
            "        total = value + 1\n"
            "        return total\n\n\n"
            "class Right:\n"
            "    def scope(self, value):\n"
            "        total = value + 2\n"
            "        return total\n"
        )
        self.assertEqual([unit["heading"] for unit in self._functions(source)], ["scope:2", "scope:8"])

    def test_a_nested_function_is_not_a_second_unit_beside_its_parent(self):
        source = (
            "def outer(value):\n"
            "    def inner(step):\n"
            "        total = step + 1\n"
            "        return total\n"
            "    return inner(value)\n"
        )
        self.assertEqual([unit["heading"] for unit in self._functions(source)], ["outer:1"])

    def test_an_unparsable_module_yields_nothing(self):
        self.assertEqual(self._functions("def broken(:\n"), [])

    def test_code_findings_do_not_need_two_matching_units(self):
        units = [
            {"doc": "a.py", "heading": "one", "text": "def one(): return 1", "kind": "function"},
            {"doc": "b.py", "heading": "two", "text": "def two(): return 1", "kind": "function"},
        ]
        self.assertEqual(similarity._findings([(0.97, 0, 1)], units, require_two=False)[0]["best"], 0.97)
        self.assertEqual(similarity._findings([(0.97, 0, 1)], units), [])


class SimilaritySourceTests(unittest.TestCase):
    def test_a_changed_new_or_removed_document_is_reported(self):
        """a report that still names a deleted document no longer describes the tree."""
        previous = {"a.md": "one", "b.md": "two", "gone.md": "three"}
        current = {"a.md": "one", "b.md": "changed", "c.md": "four"}
        self.assertEqual(similarity._changed_sources(previous, current), ["b.md", "c.md", "gone.md"])

    def test_an_unchanged_tree_reports_nothing(self):
        self.assertEqual(similarity._changed_sources({"a.md": "one"}, {"a.md": "one"}), [])

    def test_the_embedding_server_follows_the_llamacpp_default(self):
        """one llama.cpp default across uses. An embedding override is the only way to diverge."""
        from src.config import launcher_base as base_cfg

        settings = base_cfg.EMBEDDINGS_SERVER
        self.assertEqual(settings.build, base_cfg.llamacpp_build("embeddings"))
        self.assertEqual(
            settings.exe.parts[-2:], (base_cfg.llamacpp_build("embeddings"), project_cfg.exe_name("llama-server"))
        )
        self.assertEqual(settings.env, dict(base_cfg.LLAMACPP_BUILDS[base_cfg.llamacpp_build("embeddings")].env))


if __name__ == "__main__":
    unittest.main()
