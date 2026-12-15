"""Moving a module: the one owner of import syntax and dotted module names."""

import contextlib
import io
import unittest
from pathlib import Path

from scripts.tools.maintenance import rewrite_imports


class MoveParsingTests(unittest.TestCase):
    def test_a_move_pairs_two_dotted_modules(self):
        self.assertEqual(rewrite_imports._parse_moves(["a.b=c.d"]), {"a.b": "c.d"})

    def test_a_move_cannot_name_a_non_identifier(self):
        with self.assertRaisesRegex(ValueError, "dotted identifiers"):
            rewrite_imports._parse_moves(["a.b=c d"])

    def test_a_run_without_a_move_is_refused(self):
        with self.assertRaisesRegex(ValueError, "at least one"):
            rewrite_imports._parse_moves([])

    def test_conflicting_targets_for_one_module_are_refused(self):
        with self.assertRaisesRegex(ValueError, "Conflicting mappings"):
            rewrite_imports._parse_moves(["a=b", "a=c"])


class RemapTests(unittest.TestCase):
    def test_a_longer_mapping_wins_over_its_prefix(self):
        moves = {"a": "x", "a.b": "y.z"}
        self.assertEqual(rewrite_imports._remap("a.b.c", moves), "y.z.c")
        self.assertEqual(rewrite_imports._remap("a.c", moves), "x.c")
        self.assertEqual(rewrite_imports._remap("ab", moves), "ab")


class SourceTests(unittest.TestCase):
    def _rewritten(self, source: str, moves: dict[str, str]) -> str:
        updated, _changes = rewrite_imports.rewrite_source(source, Path("caller.py"), moves)
        return updated

    def test_an_import_statement_moves_with_its_module(self):
        self.assertEqual(self._rewritten("import old.mod\n", {"old.mod": "new.mod"}), "import new.mod\n")

    def test_an_imported_name_that_moved_alone_gets_its_own_from_line(self):
        source = "from old import a, b\n"
        self.assertEqual(self._rewritten(source, {"old.a": "other.a"}), "from other import a\nfrom old import b\n")

    def test_a_moved_package_keeps_the_name_it_imports(self):
        self.assertEqual(
            self._rewritten("from old.mod import helper\n", {"old.mod": "new.place"}), "from new.place import helper\n"
        )

    def test_an_alias_survives_the_move(self):
        self.assertEqual(
            self._rewritten("from old import a as first\n", {"old.a": "new.a"}), "from new import a as first\n"
        )

    def test_a_dotted_name_outside_an_import_moves_too(self):
        self.assertEqual(self._rewritten('NAME = "old.mod"\n', {"old.mod": "new.mod"}), 'NAME = "new.mod"\n')

    def test_a_longer_module_sharing_the_prefix_is_untouched(self):
        source = "import old.mod_extra\n"
        self.assertEqual(self._rewritten(source, {"old.mod": "new.mod"}), source)

    def test_an_import_comment_is_left_for_a_person(self):
        source = "from old import a  # noqa\n"
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self._rewritten(source, {"old.a": "new.a"}), source)
        self.assertIn("needs manual review", output.getvalue())

    def test_unparsable_python_is_returned_unchanged_with_a_warning(self):
        source = "def broken(:\n"
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self._rewritten(source, {"old": "new"}), source)
        self.assertIn("Skipped unparsable Python", output.getvalue())


class DottedTests(unittest.TestCase):
    def test_a_dotted_name_rewrites_only_as_a_whole_name(self):
        self.assertEqual(
            rewrite_imports.rewrite_dotted("import old.mod\n", {"old.mod": "new.mod"}), ("import new.mod\n", 1)
        )
        self.assertEqual(rewrite_imports.rewrite_dotted("old_old.mod", {"old.mod": "new.mod"}), ("old_old.mod", 0))

    def test_a_name_inside_a_longer_module_is_not_truncated(self):
        self.assertEqual(rewrite_imports.rewrite_dotted("old.mod_extra", {"old.mod": "new.mod"}), ("old.mod_extra", 0))


if __name__ == "__main__":
    unittest.main()
