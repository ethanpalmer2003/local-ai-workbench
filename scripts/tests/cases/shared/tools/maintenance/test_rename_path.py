"""Renaming a path repoints its references and reports the ones it could not reach."""

import contextlib
import io
import subprocess
import unittest
from pathlib import Path

from scripts.tests.shared.paths import CasePaths
from scripts.tools.maintenance import rename_path


class MoveParsingTests(unittest.TestCase):
    def test_a_move_pairs_two_repo_relative_paths(self):
        self.assertEqual(rename_path._parse_moves(["notes/OLD.md=notes/NEW.md"]), {"notes/OLD.md": "notes/NEW.md"})

    def test_a_move_cannot_escape_the_workspace(self):
        for value in ("../outside.md=notes/NEW.md", "notes/OLD.md=D:/work/elsewhere.md"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "inside the workspace"):
                rename_path._parse_moves([value])

    def test_conflicting_targets_for_one_source_are_refused(self):
        with self.assertRaisesRegex(ValueError, "Conflicting mappings"):
            rename_path._parse_moves(["notes/OLD.md=notes/A.md", "notes/OLD.md=notes/B.md"])

    def test_a_file_keeps_its_basename_and_path_spellings(self):
        forms = dict(rename_path._reference_forms("notes/LABELS.md", "notes/GROUPINGS-INDEX.md"))
        self.assertEqual(forms["LABELS.md"], "GROUPINGS-INDEX.md")
        self.assertEqual(forms["notes/LABELS.md"], "notes/GROUPINGS-INDEX.md")

    def test_a_folder_move_stops_at_the_path(self):
        self.assertEqual(
            rename_path._reference_forms("scripts/config/shared", "scripts/config/common"),
            [
                ("scripts/config/shared", "scripts/config/common"),
                ("scripts\\config\\shared", "scripts\\config\\common"),
            ],
        )

    def test_a_python_module_also_renames_its_dotted_name(self):
        self.assertEqual(
            rename_path._dotted_forms("scripts/tests/scoping.py", "scripts/tests/selection.py"),
            [("scripts.tests.scoping", "scripts.tests.selection")],
        )

    def test_a_package_init_and_a_folder_have_no_dotted_form(self):
        self.assertEqual(rename_path._dotted_forms("scripts/tests/__init__.py", "scripts/tests/sub/__init__.py"), [])
        self.assertEqual(rename_path._dotted_forms("scripts/config/shared", "scripts/config/common"), [])


class ImportRewriteTests(unittest.TestCase):
    def _rewritten(self, text: str, old: str, new: str) -> str:
        dotted = rename_path._moved_forms({old: new})
        updated, _changes = rename_path._rewrite_text(text, [], dotted, path=Path("caller.py"))
        return updated

    def test_a_module_imported_by_name_is_renamed_and_its_alias_kept(self):
        text = "from scripts.tests import scoping, other\nfrom scripts.tests import scoping as scope\n"
        rewritten = self._rewritten(text, "scripts/tests/scoping.py", "scripts/tests/selection.py")
        self.assertEqual(
            rewritten, "from scripts.tests import selection, other\nfrom scripts.tests import selection as scope\n"
        )

    def test_a_module_that_moved_to_another_package_is_imported_from_the_new_one(self):
        """naming the module by its old package would leave an import that no longer resolves."""
        rewritten = self._rewritten("from scripts.old import a\n", "scripts/old/a.py", "scripts/new/b.py")
        self.assertEqual(rewritten, "from scripts.new import b\n")

    def test_usages_of_a_renamed_from_import_follow_the_new_name(self):
        text = "from scripts.tests import scoping\nvalue = scoping.select()\n"
        rewritten = self._rewritten(text, "scripts/tests/scoping.py", "scripts/tests/selection.py")
        self.assertEqual(rewritten, "from scripts.tests import selection\nvalue = selection.select()\n")

    def test_an_aliased_import_keeps_its_usages(self):
        text = "from scripts.tests import scoping as scope\nvalue = scope.select()\n"
        rewritten = self._rewritten(text, "scripts/tests/scoping.py", "scripts/tests/selection.py")
        self.assertEqual(rewritten, "from scripts.tests import selection as scope\nvalue = scope.select()\n")

    def test_another_package_and_a_longer_name_are_untouched(self):
        text = "from scripts.other import scoping\nfrom scripts.tests import scoping_extras\n"
        self.assertEqual(self._rewritten(text, "scripts/tests/scoping.py", "scripts/tests/selection.py"), text)


class ReferenceRewriteTests(unittest.TestCase):
    def test_references_in_prose_code_and_batches_are_rewritten(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "notes").mkdir()
            (root / "notes" / "doc.md").write_text("See [labels](OLD-INDEX.md) and OLD-INDEX.md.\n", encoding="utf-8")
            (root / "script.py").write_text('PATH = "notes/OLD-INDEX.md"\n', encoding="utf-8")
            (root / "run.bat").write_text(
                "python -m scripts.tools.reporting.yaml_table notes\\OLD-INDEX.md\n", encoding="utf-8"
            )
            moves = {"notes/OLD-INDEX.md": "notes/NEW-INDEX.md"}
            changed = rename_path._rewrite_references(moves, dry_run=False, root=root)
            self.assertEqual(len(changed), 3)
            doc = (root / "notes" / "doc.md").read_text(encoding="utf-8")
            self.assertNotIn("OLD-INDEX", doc, "every spelling beside the moved file is repointed")
            self.assertIn("[labels](NEW-INDEX.md)", doc)
            self.assertIn("notes/NEW-INDEX.md", (root / "script.py").read_text(encoding="utf-8"))
            self.assertIn("notes\\NEW-INDEX.md", (root / "run.bat").read_text(encoding="utf-8"))

    def test_a_unique_bare_basename_is_rewritten_beyond_its_directory(self):
        """a parent README lists a subdirectory's files by bare name. When the tree holds one file.

        by that name, the bare spelling can only mean the
        moved one, wherever it appears.
        """
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "review" / "audit" / "low.py").parent.mkdir(parents=True)
            (root / "review" / "audit" / "low.py").write_text("", encoding="utf-8")
            (root / "tools").mkdir()
            (root / "tools" / "README.md").write_text(
                "`low.py` checks labels. `xlow.py` is a different tool.\n", encoding="utf-8"
            )
            (root / "notes").mkdir()
            (root / "notes" / "doc.md").write_text("See low.py.\n", encoding="utf-8")
            rename_path._rewrite_references(
                {"review/audit/low.py": "review/audit/windows_low.py"}, dry_run=False, root=root
            )
            readme = (root / "tools" / "README.md").read_text(encoding="utf-8")
            doc = (root / "notes" / "doc.md").read_text(encoding="utf-8")
        self.assertIn("`windows_low.py` checks labels", readme)
        self.assertIn("`xlow.py` is a different tool", readme, "a longer name sharing the basename is untouched")
        self.assertIn("windows_low.py", doc)

    def test_a_longer_name_sharing_the_basename_is_untouched(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "suites").mkdir()
            (root / "suites" / "README.md").write_text("[smoke](frameworks_smoke.py)\n", encoding="utf-8")
            (root / "asr").mkdir()
            (root / "asr" / "smoke.py").write_text("X = 1\n", encoding="utf-8")
            rename_path._rewrite_references(
                {"speech/asr/smoke.py": "speech/asr/parakeetcpp.py"}, dry_run=False, root=root
            )
            readme = (root / "suites" / "README.md").read_text(encoding="utf-8")
        self.assertIn("frameworks_smoke.py", readme, "a longer name sharing the basename is a different file")

    def test_a_dry_run_reports_without_writing(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            target = root / "doc.md"
            target.write_text("notes/OLD-INDEX.md\n", encoding="utf-8")
            changed = rename_path._rewrite_references(
                {"notes/OLD-INDEX.md": "notes/NEW-INDEX.md"}, dry_run=True, root=root
            )
            self.assertEqual(len(changed), 1)
            self.assertIn("OLD-INDEX", target.read_text(encoding="utf-8"))

    def test_both_import_spellings_of_a_moved_module_are_repointed(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "use.py").write_text(
                "from scripts.tests import scoping\nfrom scripts.tests.scoping import select\n", encoding="utf-8"
            )
            rename_path._rewrite_references(
                {"scripts/tests/scoping.py": "scripts/tests/selection.py"}, dry_run=False, root=root
            )
            text = (root / "use.py").read_text(encoding="utf-8")
        self.assertNotIn("scoping", text)
        self.assertIn("from scripts.tests import selection", text)
        self.assertIn("from scripts.tests.selection import select", text)

    def test_a_basename_the_tree_shares_is_never_rewritten_bare(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            for name in ("a", "b"):
                (root / name).mkdir()
                (root / name / "README.md").write_text(f"# {name}\n", encoding="utf-8")
            (root / "doc.md").write_text("See [a](a/README.md) and b/README.md.\n", encoding="utf-8")
            rename_path._rewrite_references({"a/README.md": "a/RETIRED.md"}, dry_run=False, root=root)
            doc = (root / "doc.md").read_text(encoding="utf-8")
        self.assertIn("[a](a/RETIRED.md)", doc)
        self.assertIn("b/README.md", doc)
        self.assertEqual(doc.count("RETIRED"), 1, "only the moved file's own path changes")

    def test_a_nested_frameworks_folder_is_rewritten_but_the_root_one_is_not(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "notes").mkdir()
            (root / "notes" / "OLD-INDEX.md").write_text("", encoding="utf-8")
            nested = root / "scripts" / "download" / "frameworks"
            nested.mkdir(parents=True)
            page = nested / "page.md"
            page.write_text("See notes/OLD-INDEX.md.\n", encoding="utf-8")
            (root / "frameworks").mkdir()
            junk = root / "frameworks" / "junk.md"
            junk.write_text("See notes/OLD-INDEX.md.\n", encoding="utf-8")
            rename_path._rewrite_references({"notes/OLD-INDEX.md": "notes/NEW-INDEX.md"}, dry_run=False, root=root)
            self.assertIn("notes/NEW-INDEX.md", page.read_text(encoding="utf-8"))
            self.assertIn(
                "notes/OLD-INDEX.md", junk.read_text(encoding="utf-8"), "the root workspace tree stays out of the scan"
            )


class PreviewTests(unittest.TestCase):
    def test_a_preview_counts_references_without_writing(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "a.md").write_text("notes/OLD.md and notes/OLD.md\n", encoding="utf-8")
            planned = rename_path._preview({"notes/OLD.md": "notes/NEW.md"}, root=root)
            self.assertEqual([(path.name, count) for path, count in planned], [("a.md", 2)])
            self.assertIn("OLD", (root / "a.md").read_text(encoding="utf-8"))

    def test_without_apply_main_reports_the_count_and_writes_nothing(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "a.md").write_text("notes/OLD.md\n", encoding="utf-8")
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                self.assertEqual(rename_path.main(["--move", "notes/OLD.md=notes/NEW.md"], root=root), 0)
            self.assertIn("OLD", (root / "a.md").read_text(encoding="utf-8"))
        self.assertIn("[PREVIEW] 1 rewritable reference(s) in 1 file(s)", printed.getvalue())
        self.assertIn("[NEXT] re-run with --apply", printed.getvalue())

    def test_a_preview_names_the_forms_the_rewrite_cannot_touch(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "use.py").write_text('KEY = "speech/asr"\nJOINED = ROOT / "speech" / "asr"\n', encoding="utf-8")
            (root / "page.html").write_text("speech/asr\n", encoding="utf-8")
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                self.assertEqual(rename_path.main(["--move", "speech/asr=speech/voice"], root=root), 0)
            output = printed.getvalue()
        self.assertIn("key speech/asr", output)
        self.assertIn("join speech/asr", output)
        self.assertIn("page.html", output)

    def test_a_segmented_join_counts_only_the_moved_path(self):
        text = 'A = ROOT / "speech" / "asr"\nB = ROOT / "speech" / "tts"\nC = "speech" / "asr"\n'
        self.assertEqual(rename_path._join_hits(text, "speech/asr"), 2)


class CollapseTests(unittest.TestCase):
    def test_a_collapse_moves_the_module_and_repoints_both_import_spellings(self):
        """the model-free suite forbids a real process. Git is never asked here."""
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            package = root / "scripts" / "use"
            package.mkdir(parents=True)
            (package / "__init__.py").write_text('"""One module."""\n', encoding="utf-8")
            (package / "impl.py").write_text("VALUE = 1\n", encoding="utf-8")
            (root / "scripts" / "caller.py").write_text(
                "from scripts.use import impl\nfrom scripts.use.impl import VALUE\n", encoding="utf-8"
            )
            rename_path._collapse(
                "scripts/use",
                "scripts/use_impl.py",
                dry_run=False,
                root=root,
                runner=lambda *_args, **_kwargs: subprocess.CompletedProcess([], 1, stdout="", stderr=""),
            )
            self.assertFalse(package.exists())
            self.assertTrue((root / "scripts" / "use_impl.py").is_file())
            caller = (root / "scripts" / "caller.py").read_text(encoding="utf-8")
        self.assertIn("from scripts import use_impl", caller)
        self.assertIn("from scripts.use_impl import VALUE", caller)

    def test_an_init_that_holds_code_is_refused(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            package = root / "scripts" / "use"
            package.mkdir(parents=True)
            (package / "__init__.py").write_text("VALUE = 1\n", encoding="utf-8")
            (package / "impl.py").write_text("OTHER = 2\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "merge it into the module"):
                rename_path._collapse_plan("scripts/use", "scripts/use.py", root=root)

    def test_a_package_with_a_subdirectory_is_refused(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            package = root / "scripts" / "use"
            (package / "child").mkdir(parents=True)
            (package / "__init__.py").write_text("", encoding="utf-8")
            (package / "impl.py").write_text("VALUE = 1\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "subdirectory"):
                rename_path._collapse_plan("scripts/use", "scripts/use.py", root=root)


class ScanScopeTests(unittest.TestCase):
    def test_the_scan_never_enters_a_workspace_tree(self):
        """a whole-workspace walk is the way this tool goes from a fifth of a second to minutes."""
        root_level = {"data", "frameworks", "trash", "runs", ".qmd", "graphify-out"}
        scanned = [path.relative_to(rename_path.ROOT) for path in rename_path._text_files(rename_path.ROOT)]
        self.assertFalse(
            [str(path) for path in scanned if path.parts and path.parts[0] in root_level],
            "a workspace tree at the root is never a source",
        )
        self.assertTrue(
            any("frameworks" in path.parts for path in scanned),
            "a nested frameworks folder is source, not a workspace tree",
        )
        self.assertLess(len(scanned), 10_000, "scan grew past the maintained source tree")


if __name__ == "__main__":
    unittest.main()
