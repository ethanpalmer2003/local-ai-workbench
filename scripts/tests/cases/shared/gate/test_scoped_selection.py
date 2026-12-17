"""Test selection: the suite runs the classes a change can reach, and every class when it cannot tell."""

import ast
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.shared import code_changes
from scripts.shared import import_graph as graph_api
from scripts.tests import scoped_selection
from scripts.tests.shared.paths import CasePaths


def _graph(edges: dict[str, tuple[str, ...]]) -> graph_api.ImportGraph:
    graph = graph_api.ImportGraph()
    graph.add_nodes_from(edges)
    graph.add_edges_from((name, target) for name, targets in edges.items() for target in targets)
    return graph


class TestSelection(unittest.TestCase):
    def setUp(self) -> None:
        """the selector reads upstream copies in one batch. These tests judge the walk, not git."""
        patcher = patch.object(code_changes, "upstream_texts", return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_module_name_maps_files_and_packages(self):
        """runtime state lives at the repository root now, so it is not a module path.

        a data or template file under scripts/ is not a
        module, so it is an unmodelled path
        """
        cases = (
            ("scripts/tools/maintenance/model_admin.py", "scripts.tools.maintenance.model_admin"),
            ("scripts/tools/__init__.py", "scripts.tools"),
            ("notes/TODO.md", None),
            ("README.md", None),
            ("runs/state/logs/a.py", None),
            ("scripts/config/models/catalog.json", None),
            ("scripts/benchmarks/README.md", None),
            ("scripts/config/llamacpp/chat_template.jinja", None),
        )
        for path, expected in cases:
            self.assertEqual(graph_api._module_name(path), expected, path)

    def test_relative_imports_resolve_within_the_package(self):
        source = "from . import sibling\nfrom .sibling import thing\nfrom ..parent import other\n"
        tree = ast.parse(source)
        names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                base = graph_api._from_import_target(node, "scripts.pkg.module", False)
                if base:
                    names.add(base)
                    names.update(f"{base}.{alias.name}" for alias in node.names)
        self.assertEqual(
            names,
            {
                "scripts.pkg",
                "scripts.pkg.sibling",
                "scripts.pkg.sibling.thing",
                "scripts.parent",
                "scripts.parent.other",
            },
        )

    def test_a_relative_import_beyond_the_top_package_names_nothing(self):
        tree = ast.parse("from ..outside import thing\n")
        node = next(node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom))
        self.assertIsNone(graph_api._from_import_target(node, "scripts.pkg", False))

    def test_a_submodule_depends_on_the_known_parent_packages(self):
        """`scripts/__init__.py` names no module, so `scripts` itself never becomes a parent package."""
        listing = "scripts/__init__.py\nscripts/pkg/__init__.py\nscripts/pkg/module.py\n"
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            for relative in ("scripts/__init__.py", "scripts/pkg/__init__.py", "scripts/pkg/module.py"):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("", encoding="utf-8")
            with patch.object(graph_api, "git_text", return_value=listing):
                edges = graph_api.import_graph(root)
        self.assertEqual(set(edges.successors("scripts.pkg.module")), {"scripts.pkg"})

    def test_an_unparsable_file_has_no_tree(self):
        with CasePaths(__file__).temporary_directory() as folder:
            broken = Path(folder) / "broken.py"
            broken.write_text("def broken(:\n", encoding="utf-8")
            self.assertIsNone(graph_api.ast_parse_text_or_file(broken))

    def test_text_with_a_null_byte_has_no_tree(self):
        self.assertIsNone(graph_api.ast_parse_text_or_file("x = 1\x00\n"))

    def test_a_chain_of_importers_counts_one_hop_by_default(self):
        edges = _graph({"scripts.a": ("scripts.b",), "scripts.b": ("scripts.c",), "scripts.c": (), "scripts.z": ()})
        self.assertEqual(
            graph_api.find_affected_modules(edges, {"scripts.c"}, depth=graph_api.REACH_DEPTH),
            {"scripts.c", "scripts.b"},
        )
        self.assertEqual(graph_api.find_affected_modules(edges, {"scripts.c"}), {"scripts.c", "scripts.b", "scripts.a"})

    def test_a_two_hop_dependent_is_in_scope_while_the_cap_allows_it(self):
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        edges = _graph(
            {
                "scripts.review.checks.docs": (),
                "scripts.review.checks.links": ("scripts.review.checks.docs",),
                "scripts.tests.cases.review.checks.test_docs": ("scripts.review.checks.links",),
            }
        )
        with (
            patch.object(code_changes, "_code_changed_since_upstream", return_value=True),
            patch.object(scoped_selection, "import_graph", return_value=edges),
        ):
            chosen = scoped_selection.select_test_classes((PointerTests,), change_set=["scripts/review/checks/docs.py"])
        self.assertEqual(chosen.kept, (PointerTests,))
        self.assertIn("2 hops", chosen.reason)

    def test_the_walk_keeps_walking_until_a_hop_adds_no_module(self):
        classes = tuple(
            type(f"Dep{index}", (unittest.TestCase,), {"__module__": f"m.{name}"})
            for index, name in enumerate(("b", "c", "d"))
        )
        edges = _graph(
            {"scripts.review.checks.docs": (), "m.b": ("scripts.review.checks.docs",), "m.c": ("m.b",), "m.d": ("m.c",)}
        )
        with (
            patch.object(code_changes, "_code_changed_since_upstream", return_value=True),
            patch.object(scoped_selection, "import_graph", return_value=edges),
        ):
            chosen = scoped_selection.select_test_classes(classes, change_set=["scripts/review/checks/docs.py"])
        self.assertEqual(chosen.kept, classes, "three dependent classes are all under the cap")
        self.assertIn("3 hops", chosen.reason, "the fourth hop adds no module, so the walk stops there")

    def test_a_two_hop_dependent_is_dropped_once_the_cap_is_reached(self):
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        edges = _graph(
            {
                "scripts.review.checks.docs": (),
                "scripts.review.checks.links": ("scripts.review.checks.docs",),
                "scripts.tests.cases.review.checks.test_docs": ("scripts.review.checks.links",),
            }
        )
        with (
            patch.object(code_changes, "_code_changed_since_upstream", return_value=True),
            patch.object(scoped_selection, "import_graph", return_value=edges),
            patch.object(scoped_selection, "HOP_CLASS_CAP", 0),
        ):
            chosen = scoped_selection.select_test_classes((PointerTests,), change_set=["scripts/review/checks/docs.py"])
        self.assertEqual(chosen.kept, (), "the cap leaves the two-hop dependent to the full run")

    def test_a_change_keeps_the_classes_that_import_it(self):
        from scripts.tests.cases.koboldcpp.test_kobold_options import KoboldOptionTests
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        edges = _graph(
            {
                "scripts.review.checks.docs": (),
                "scripts.launchers.koboldcpp.kobold": (),
                "scripts.tests.cases.review.checks.test_docs": ("scripts.review.checks.docs",),
                "scripts.tests.cases.koboldcpp.test_kobold_options": ("scripts.launchers.koboldcpp.kobold",),
            }
        )
        groups = (PointerTests, KoboldOptionTests)
        with (
            patch.object(code_changes, "_code_changed_since_upstream", return_value=True),
            patch.object(scoped_selection, "import_graph", return_value=edges),
        ):
            chosen = scoped_selection.select_test_classes(groups, change_set=["scripts/review/checks/docs.py"])
        self.assertEqual(chosen.kept, (PointerTests,))
        self.assertEqual(chosen.dropped, (KoboldOptionTests,))

    def test_the_launcher_block_is_in_the_graph_like_any_other_class(self):
        from scripts.tests.cases.suites.frameworks_smoke import DEFAULT_CLASSES, ProxyHTTP

        edges = _graph(
            {
                "scripts.launchers.audiocpp.audiocpp_proxy": (),
                "scripts.tests.cases.suites.frameworks_smoke_proxy": ("scripts.launchers.audiocpp.audiocpp_proxy",),
            }
        )
        with (
            patch.object(code_changes, "_code_changed_since_upstream", return_value=True),
            patch.object(scoped_selection, "import_graph", return_value=edges),
        ):
            kept = scoped_selection.select_test_classes(
                DEFAULT_CLASSES, change_set=["scripts/launchers/audiocpp/audiocpp_proxy.py"]
            )
            dropped = scoped_selection.select_test_classes(
                DEFAULT_CLASSES, change_set=["scripts/tools/maintenance/rename_path.py"]
            )
        self.assertEqual(kept.kept, (ProxyHTTP,), "a proxy change keeps the loopback tests that drive it")
        self.assertEqual(dropped.kept, (), "nothing outside the launcher wiring keeps the block")

    def test_a_non_python_change_runs_no_class(self):
        groups = (TestSelection,)
        for paths in (["notes/TODO.md"], ["scripts/config/models/catalog.json"], ["scripts/benchmarks/README.md"]):
            with self.subTest(paths=paths):
                chosen = scoped_selection.select_test_classes(groups, change_set=paths)
                self.assertEqual(chosen.kept, ())
                self.assertEqual(chosen.dropped, groups)
                self.assertEqual(chosen.reason, "non-module change only, nothing ran")

    def test_the_manifests_keep_every_class(self):
        groups = (TestSelection,)
        for path in ("scripts/tests/registry.py", "scripts/tests/run.py", "scripts/tests/scoped_selection.py"):
            with self.subTest(path=path), patch.object(code_changes, "_code_changed_since_upstream", return_value=True):
                chosen = scoped_selection.select_test_classes(groups, change_set=[path])
                self.assertEqual(chosen.kept, groups)
                self.assertIn("manifest change", chosen.reason)

    def test_a_lock_config_or_package_init_runs_no_class(self):
        """the package init is a code change here, so the reason is the missing module, not the tree."""
        for path in ("pyproject.toml", "uv.lock", "scripts/__init__.py"):
            with self.subTest(path=path), patch.object(code_changes, "_code_changed_since_upstream", return_value=True):
                chosen = scoped_selection.select_test_classes((TestSelection,), change_set=[path])
                self.assertEqual(chosen.kept, ())
                self.assertEqual(chosen.reason, "non-module change only, nothing ran")

    def test_a_comment_edit_to_a_trigger_runs_nothing(self):
        with patch.object(code_changes, "_code_changed_since_upstream", return_value=False):
            chosen = scoped_selection.select_test_classes(
                (TestSelection,), change_set=["scripts/tests/scoped_selection.py"]
            )
        self.assertEqual(chosen.kept, ())
        self.assertEqual(chosen.reason, "Python prose change only, nothing ran")

    def test_a_comment_edit_to_an_ordinary_module_runs_nothing(self):
        with patch.object(code_changes, "_code_changed_since_upstream", return_value=False):
            chosen = scoped_selection.select_test_classes((TestSelection,), change_set=["scripts/shared/consent.py"])
        self.assertEqual(chosen.kept, ())
        self.assertEqual(chosen.reason, "Python prose change only, nothing ran")

    def test_a_module_with_unchanged_code_beside_a_document_runs_nothing(self):
        with patch.object(
            code_changes, "_code_changed_since_upstream", side_effect=lambda path, *_: not path.endswith(".py")
        ):
            chosen = scoped_selection.select_test_classes(
                (TestSelection,), change_set=["scripts/shared/consent.py", "notes/TODO.md"]
            )
        self.assertEqual(chosen.kept, ())
        self.assertEqual(chosen.reason, "non-module change only, nothing ran")

    def test_a_docstring_only_trigger_beside_code_still_scopes(self):
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        edges = _graph(
            {
                "scripts.review.checks.docs": (),
                "scripts.tests.cases.review.checks.test_docs": ("scripts.review.checks.docs",),
            }
        )
        with (
            patch.object(
                code_changes,
                "_code_changed_since_upstream",
                side_effect=lambda path, *_: path not in scoped_selection.FULL_TRIGGERS,
            ),
            patch.object(scoped_selection, "import_graph", return_value=edges),
        ):
            chosen = scoped_selection.select_test_classes(
                (PointerTests,), change_set=["scripts/tests/run.py", "scripts/review/checks/docs.py"]
            )
        self.assertEqual(chosen.kept, (PointerTests,))
        self.assertEqual(chosen.reason, "Python module change. 2 of 2 modules reachable")

    def test_a_deleted_module_keeps_every_class(self):
        chosen = scoped_selection.select_test_classes((TestSelection,), change_set=["scripts/tools/removed.py"])
        self.assertEqual(chosen.kept, (TestSelection,))
        self.assertEqual(chosen.reason, "Python file deleted, every class ran")

    def test_every_trigger_path_exists(self):
        for path in scoped_selection.FULL_TRIGGERS:
            with self.subTest(path=path):
                self.assertTrue((scoped_selection.project_cfg.BASE_DIR / path).is_file(), path)

    def test_a_docstring_or_comment_edit_compares_equal(self):
        before = ast.parse('"""Old."""\n\n\ndef run() -> None:\n    """Doc."""\n    print(1)\n')
        after = ast.parse('"""New."""\n\n\n# a comment\ndef run() -> None:\n    """Other."""\n    print(1)\n')
        changed = ast.parse('"""New."""\n\n\ndef run() -> None:\n    """Other."""\n    print(2)\n')
        self.assertEqual(code_changes._dump_without_docstrings(before), code_changes._dump_without_docstrings(after))
        self.assertNotEqual(
            code_changes._dump_without_docstrings(before), code_changes._dump_without_docstrings(changed)
        )

    def test_a_docstring_only_function_still_compares_equal(self):
        before = ast.parse('def f():\n    """Old."""\n')
        after = ast.parse('def f():\n    """New."""\n')
        self.assertEqual(code_changes._dump_without_docstrings(before), code_changes._dump_without_docstrings(after))

    def test_a_docstring_only_body_matches_a_pass(self):
        docstring = ast.parse('def f():\n    """Doc."""\n')
        pass_only = ast.parse("def f():\n    pass\n")
        self.assertEqual(
            code_changes._dump_without_docstrings(docstring), code_changes._dump_without_docstrings(pass_only)
        )

    def test_unchanged_code_is_read_from_upstream(self):
        """a path git cannot answer for is a real change, so a missing copy never hides the edit."""
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "scripts").mkdir()
            target = root / "scripts" / "run.py"
            target.write_text('"""New docstring."""\nVALUE = 1\n', encoding="utf-8")
            previous = '"""Old docstring."""\nVALUE = 1\n'
            self.assertFalse(code_changes._code_changed_since_upstream("scripts/run.py", previous, root))
            target.write_text('"""New docstring."""\nVALUE = 2\n', encoding="utf-8")
            self.assertTrue(code_changes._code_changed_since_upstream("scripts/run.py", previous, root))
            self.assertTrue(code_changes._code_changed_since_upstream("scripts/run.py", None, root))

    def test_a_python_change_beside_a_document_still_scopes(self):
        from scripts.tests.cases.koboldcpp.test_kobold_options import KoboldOptionTests
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        edges = _graph(
            {
                "scripts.review.checks.docs": (),
                "scripts.tests.cases.review.checks.test_docs": ("scripts.review.checks.docs",),
                "scripts.tests.cases.koboldcpp.test_kobold_options": (),
            }
        )
        groups = (PointerTests, KoboldOptionTests)
        with (
            patch.object(code_changes, "_code_changed_since_upstream", return_value=True),
            patch.object(scoped_selection, "import_graph", return_value=edges),
        ):
            chosen = scoped_selection.select_test_classes(
                groups, change_set=["scripts/review/checks/docs.py", "notes/TODO.md"]
            )
        self.assertEqual(chosen.kept, (PointerTests,))
        self.assertEqual(chosen.dropped, (KoboldOptionTests,))

    def test_an_empty_change_set_runs_no_class(self):
        chosen = scoped_selection.select_test_classes((TestSelection,), change_set=[])
        self.assertEqual(chosen.kept, ())
        self.assertEqual(chosen.reason, "no paths changed, nothing ran")

    def test_a_branch_without_an_upstream_runs_every_class(self):
        from scripts.shared.file_sets import NoUpstreamError

        with patch.object(scoped_selection, "changed_since_upstream", side_effect=NoUpstreamError):
            chosen = scoped_selection.select_test_classes((TestSelection,))
        self.assertEqual(chosen.kept, (TestSelection,))
        self.assertEqual(chosen.reason, "no upstream ref, every class ran")

    def test_all_keeps_every_class_and_never_asks_git(self):
        groups = (TestSelection,)
        with patch.object(scoped_selection, "changed_since_upstream", side_effect=AssertionError("git was asked")):
            self.assertEqual(scoped_selection.select_test_classes(groups, full=True).kept, groups)
            self.assertEqual(
                scoped_selection.select_test_classes(groups, full=True).reason, "--all given, every class ran"
            )

    def test_every_class_is_kept_or_dropped_exactly_once(self):
        from scripts.tests.cases.koboldcpp.test_kobold_options import KoboldOptionTests
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        groups = (PointerTests, KoboldOptionTests)
        edges = _graph(
            {
                "scripts.review.checks.docs": (),
                "scripts.tests.cases.review.checks.test_docs": ("scripts.review.checks.docs",),
                "scripts.tests.cases.koboldcpp.test_kobold_options": (),
            }
        )
        with (
            patch.object(code_changes, "_code_changed_since_upstream", return_value=True),
            patch.object(scoped_selection, "import_graph", return_value=edges),
        ):
            chosen = scoped_selection.select_test_classes(groups, change_set=["scripts/review/checks/docs.py"])
        self.assertEqual(
            sorted(group.__name__ for group in (*chosen.kept, *chosen.dropped)),
            sorted(group.__name__ for group in groups),
        )
        self.assertEqual(set(chosen.kept) & set(chosen.dropped), set())

    def test_a_module_git_has_not_seen_still_reaches_its_importers(self):
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        edges = _graph({"scripts.tests.cases.review.checks.test_docs": ("scripts.review.checks.docs",)})
        with (
            patch.object(code_changes, "_code_changed_since_upstream", return_value=True),
            patch.object(scoped_selection, "import_graph", return_value=edges),
        ):
            chosen = scoped_selection.select_test_classes((PointerTests,), change_set=["scripts/review/checks/docs.py"])
        self.assertEqual(chosen.kept, (PointerTests,))

    def test_git_module_files_list_tracked_and_untracked_python_under_scripts(self):
        listing = "scripts/a.py\nscripts/b.md\nnotes/c.py\n"
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "scripts").mkdir()
            (root / "scripts" / "a.py").write_text("", encoding="utf-8")
            with patch.object(graph_api, "git_text", return_value=listing) as run:
                self.assertEqual(graph_api.git_module_files(root), {"scripts.a": root / "scripts" / "a.py"})
        run.assert_called_once_with("ls-files", "--cached", "--others", "--exclude-standard", "scripts", root=root)

    def test_the_graph_is_built_from_the_root_it_was_given(self):
        with patch.object(graph_api, "git_text", return_value="") as run:
            self.assertEqual(graph_api.git_module_files(Path("elsewhere")), {})
        run.assert_called_once()
        self.assertEqual(run.call_args.kwargs["root"], Path("elsewhere"))

    def test_a_dropped_class_never_reaches_the_change(self):
        from scripts.tests.cases.koboldcpp.test_kobold_options import KoboldOptionTests
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        edges = _graph(
            {
                "scripts.review.checks.docs": (),
                "scripts.tests.cases.review.checks.test_docs": ("scripts.review.checks.docs",),
                "scripts.tests.cases.koboldcpp.test_kobold_options": ("scripts.launchers.koboldcpp.kobold",),
            }
        )
        with (
            patch.object(code_changes, "_code_changed_since_upstream", return_value=True),
            patch.object(scoped_selection, "import_graph", return_value=edges),
        ):
            chosen = scoped_selection.select_test_classes(
                (PointerTests, KoboldOptionTests), change_set=["scripts/review/checks/docs.py"]
            )
        reach = graph_api.find_affected_modules(edges, {"scripts.review.checks.docs"}, depth=graph_api.REACH_DEPTH)
        for group in chosen.dropped:
            self.assertNotIn(group.__module__, reach, group.__name__)

    def test_a_batch_edit_selects_the_launcher_wiring_test(self):
        """a class standing in for that module, because importing it here would add an edge to the graph."""
        target = type("BatLauncherWiring", (unittest.TestCase,), {"__module__": scoped_selection.BATCH_LAUNCHER_TEST})
        with patch.object(
            scoped_selection, "import_graph", return_value=_graph({scoped_selection.BATCH_LAUNCHER_TEST: ()})
        ):
            chosen = scoped_selection.select_test_classes((target,), change_set=["bat/checks/test_all.bat"])
        self.assertEqual(chosen.kept, (target,))
        self.assertEqual(
            chosen.reason, "Python module change. 1 of 1 modules reachable; batch edit runs the launcher test"
        )

    def test_a_batch_edit_beside_a_prose_only_python_edit_still_selects_the_launcher_test(self):
        target = type("BatLauncherWiring", (unittest.TestCase,), {"__module__": scoped_selection.BATCH_LAUNCHER_TEST})
        with (
            patch.object(code_changes, "_code_changed_since_upstream", return_value=False),
            patch.object(
                scoped_selection, "import_graph", return_value=_graph({scoped_selection.BATCH_LAUNCHER_TEST: ()})
            ),
        ):
            chosen = scoped_selection.select_test_classes(
                (target,), change_set=["scripts/shared/consent.py", "bat/checks/test_all.bat"]
            )
        self.assertEqual(chosen.kept, (target,))
        self.assertIn("batch edit runs the launcher test", chosen.reason)

    def test_a_bug_target_edit_selects_the_bug_hunt_test(self):
        """a class standing in for that module, because importing it here would add an edge to the graph."""
        target = type("BugHunt", (unittest.TestCase,), {"__module__": scoped_selection.BUG_HUNT_TEST})
        with (
            patch.object(code_changes, "_code_changed_since_upstream", return_value=True),
            patch.object(scoped_selection, "import_graph", return_value=_graph({scoped_selection.BUG_HUNT_TEST: ()})),
        ):
            chosen = scoped_selection.select_test_classes((target,), change_set=["scripts/shared/staleness.py"])
        self.assertEqual(chosen.kept, (target,))
        self.assertIn("bug target change runs the bug-hunt test", chosen.reason)

    def test_an_entry_edit_selects_the_entry_help_test(self):
        """a class standing in for that module, because importing it here would add an edge to the graph."""
        target = type("EntryHelp", (unittest.TestCase,), {"__module__": scoped_selection.ENTRY_HELP_TEST})
        with (
            patch.object(code_changes, "_code_changed_since_upstream", return_value=True),
            patch.object(scoped_selection, "import_graph", return_value=_graph({scoped_selection.ENTRY_HELP_TEST: ()})),
        ):
            chosen = scoped_selection.select_test_classes(
                (target,), change_set=["scripts/launchers/llamacpp/language_practice.py"]
            )
        self.assertEqual(chosen.kept, (target,))
        self.assertIn("entry edit runs the entry-help test", chosen.reason)

    def test_a_document_beside_a_code_change_still_scopes_and_counts_as_ignored(self):
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        edges = _graph(
            {
                "scripts.review.checks.docs": (),
                "scripts.tests.cases.review.checks.test_docs": ("scripts.review.checks.docs",),
            }
        )
        with (
            patch.object(code_changes, "_code_changed_since_upstream", return_value=True),
            patch.object(scoped_selection, "import_graph", return_value=edges),
        ):
            chosen = scoped_selection.select_test_classes(
                (PointerTests,), change_set=["scripts/review/checks/docs.py", "notes/TODO.md"]
            )
        self.assertEqual(chosen.kept, (PointerTests,))
        self.assertEqual(
            chosen.reason, "Python module change. 2 of 2 modules reachable (1 path(s) outside the module graph ignored)"
        )

    def test_a_document_edit_still_selects_nothing(self):
        chosen = scoped_selection.select_test_classes((TestSelection,), change_set=["notes/TODO.md"])
        self.assertEqual(chosen.kept, ())
        self.assertEqual(chosen.reason, "non-module change only, nothing ran")

    def test_full_mode_runs_every_class(self):
        chosen = scoped_selection.select_test_classes((TestSelection,), mode="full")
        self.assertEqual(chosen.kept, (TestSelection,))
        self.assertEqual(chosen.reason, "full mode, every class ran")

    def test_an_unknown_mode_refuses(self):
        with self.assertRaisesRegex(ValueError, "unknown selection mode"):
            scoped_selection.select_test_classes((TestSelection,), mode="everything")

    def test_staged_mode_reads_the_index_set(self):
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        edges = _graph(
            {
                "scripts.review.checks.docs": (),
                "scripts.tests.cases.review.checks.test_docs": ("scripts.review.checks.docs",),
            }
        )
        with (
            patch.object(
                scoped_selection, "staged_since_head", return_value=["scripts/review/checks/docs.py"]
            ) as staged,
            patch.object(
                scoped_selection, "paths_with_code_changes", return_value=["scripts/review/checks/docs.py"]
            ) as code,
            patch.object(scoped_selection, "import_graph", return_value=edges),
        ):
            chosen = scoped_selection.select_test_classes((PointerTests,), mode="staged")
        staged.assert_called_once_with(None)
        code.assert_called_once_with(["scripts/review/checks/docs.py"], None, staged=True)
        self.assertEqual(chosen.kept, (PointerTests,))

    def test_uncommitted_mode_reads_the_working_set(self):
        with patch.object(scoped_selection, "changed_since_head", return_value=["notes/TODO.md"]) as uncommitted:
            chosen = scoped_selection.select_test_classes((TestSelection,), mode="uncommitted")
        uncommitted.assert_called_once()
        self.assertEqual(chosen.kept, ())
        self.assertEqual(chosen.reason, "non-module change only, nothing ran")

    def test_unpushed_mode_without_an_upstream_runs_every_class(self):
        from scripts.shared.file_sets import NoUpstreamError

        with patch.object(scoped_selection, "changed_since_upstream", side_effect=NoUpstreamError):
            chosen = scoped_selection.select_test_classes((TestSelection,), mode="unpushed")
        self.assertEqual(chosen.kept, (TestSelection,))
        self.assertEqual(chosen.reason, "no upstream ref, every class ran")


class AffectedClassTests(unittest.TestCase):
    def test_manifest_and_deleted_paths_keep_every_class(self):
        name = f"{TestSelection.__module__}.{TestSelection.__qualname__}"
        for paths in (["scripts/tests/run.py"], ["scripts/tools/removed.py"]):
            with self.subTest(paths=paths):
                self.assertEqual(scoped_selection.affected_class_names((TestSelection,), paths), {name})

    def test_later_python_paths_reach_only_their_importers(self):
        from scripts.tests.cases.koboldcpp.test_kobold_options import KoboldOptionTests
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        edges = _graph(
            {
                "scripts.review.checks.docs": (),
                "scripts.launchers.koboldcpp.kobold": (),
                "scripts.tests.cases.review.checks.test_docs": ("scripts.review.checks.docs",),
                "scripts.tests.cases.koboldcpp.test_kobold_options": ("scripts.launchers.koboldcpp.kobold",),
            }
        )
        with patch.object(scoped_selection, "import_graph", return_value=edges):
            names = scoped_selection.affected_class_names(
                (PointerTests, KoboldOptionTests), ["scripts/review/checks/docs.py"]
            )
        self.assertEqual(names, {f"{PointerTests.__module__}.{PointerTests.__qualname__}"})

    def test_non_python_and_document_paths_reach_no_class(self):
        self.assertEqual(scoped_selection.affected_class_names((TestSelection,), ["notes/TODO.md"]), set())


class SuiteStampTests(unittest.TestCase):
    class One(unittest.TestCase):
        pass

    class Two(unittest.TestCase):
        pass

    @staticmethod
    def _name(test_class: type[unittest.TestCase]) -> str:
        return f"{test_class.__module__}.{test_class.__qualname__}"

    @staticmethod
    def _git_answer(commits: list[tuple[str, str, list[str]]], head_tree: str = ""):
        def answer(*args: str, **_: object) -> str:
            if args[:2] == ("rev-list", "--reverse"):
                return "\n".join(sha for sha, _tree, _paths in commits)
            if args[0] == "rev-parse" and args[1] == "HEAD^{tree}":
                return head_tree or (commits[-1][1] if commits else "")
            if args[0] == "rev-parse" and args[1].endswith("^{tree}"):
                return next((tree for sha, tree, _paths in commits if f"{sha}^{{tree}}" == args[1]), "")
            if args[0] == "rev-parse" and args[1].endswith("^"):
                return "parent"
            if args[0] == "diff":
                return "\n".join(next((paths for sha, _tree, paths in commits if sha == args[-1]), []))
            return ""

        return answer

    def _stamp(self, stamp: Path, tree: str, classes: list[type[unittest.TestCase]], changed: list[str]) -> None:
        from scripts.shared import file_sets
        from scripts.tests import run

        with (
            patch.object(run, "_stamp_path", return_value=stamp),
            patch.object(file_sets, "git_text_or_none", return_value=tree),
        ):
            run.write_suite_stamp(classes, changed)

    def _run(
        self,
        stamp: Path,
        commits: list[tuple[str, str, list[str]]],
        changed: list[str],
        uncommitted: list[str] | None = None,
        classes: tuple[type[unittest.TestCase], ...] = (),
        head_tree: str = "",
        invalidated: set[str] | None = None,
    ):
        from scripts.shared import file_sets
        from scripts.tests import run

        with (
            patch.object(run, "_stamp_path", return_value=stamp),
            patch.object(file_sets, "git_text_or_none", side_effect=self._git_answer(commits, head_tree)),
            patch.object(file_sets, "changed_since_head", return_value=list(uncommitted or [])),
            patch(
                "scripts.tests.scoped_selection.affected_class_names", return_value=set(invalidated or ())
            ) as affected,
        ):
            reused = run.committed_classes(changed, classes)
        return reused, affected

    def test_a_green_commit_stamp_is_reused_for_the_same_tree_and_paths(self):
        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            self._stamp(stamp, "abc", [self.One], ["notes/TODO.md"])
            reused, _affected = self._run(
                stamp, [("c1", "abc", ["notes/TODO.md"])], ["notes/TODO.md"], classes=(self.One,)
            )
        self.assertEqual(reused, {self._name(self.One)})

    def test_a_different_tree_or_uncommitted_edit_is_not_reused(self):
        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            self._stamp(stamp, "abc", [self.One, self.Two], ["notes/TODO.md"])
            self.assertEqual(self._run(stamp, [("c1", "def", ["notes/TODO.md"])], ["notes/TODO.md"])[0], set())
            self.assertEqual(
                self._run(stamp, [("c1", "abc", ["notes/TODO.md"])], ["notes/TODO.md"], ["notes/OTHER.md"])[0], set()
            )

    def test_the_same_tree_reuses_after_an_amend_path_change(self):
        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            self._stamp(stamp, "abc", [self.One, self.Two], ["notes/OTHER.md"])
            reused, _affected = self._run(
                stamp, [("c1", "abc", ["notes/TODO.md"])], ["notes/TODO.md"], classes=(self.One, self.Two)
            )
        self.assertEqual(reused, {self._name(self.One), self._name(self.Two)})

    def test_two_unpushed_commits_compose_and_later_paths_invalidate(self):
        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            self._stamp(stamp, "t1", [self.One], ["notes/a.md"])
            self._stamp(stamp, "t2", [self.Two], ["notes/b.md"])
            commits = [("c1", "t1", ["notes/a.md"]), ("c2", "t2", ["notes/b.md"])]
            reused, affected = self._run(
                stamp,
                commits,
                ["notes/a.md", "notes/b.md"],
                classes=(self.One, self.Two),
                invalidated={self._name(self.One)},
            )
        self.assertEqual(reused, {self._name(self.Two)})
        affected.assert_called_once_with([self.One, self.Two], ["notes/b.md"])

    def test_a_commit_without_a_record_invalidates_the_earlier_stamps(self):
        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            self._stamp(stamp, "t1", [self.One], ["scripts/a.py"])
            commits = [("c1", "t1", ["scripts/a.py"]), ("c2", "t2", ["scripts/b.py"])]
            reused, _affected = self._run(
                stamp,
                commits,
                ["scripts/a.py", "scripts/b.py"],
                classes=(self.One, self.Two),
                invalidated={self._name(self.One)},
            )
        self.assertEqual(reused, set())

    def test_without_an_upstream_range_the_exact_match_still_applies(self):
        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            self._stamp(stamp, "abc", [self.One], ["notes/TODO.md"])
            reused, _affected = self._run(stamp, [], ["notes/TODO.md"], classes=(self.One,), head_tree="abc")
        self.assertEqual(reused, {self._name(self.One)})

    def test_the_legacy_single_record_file_is_read(self):
        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            stamp.write_text(
                '{"tree": "abc", "changed": ["notes/TODO.md"], "classes": ["' + self._name(self.One) + '"]}\n',
                encoding="utf-8",
            )
            reused, _affected = self._run(stamp, [("c1", "abc", ["notes/TODO.md"])], ["notes/TODO.md"])
        self.assertEqual(reused, {self._name(self.One)})


if __name__ == "__main__":
    unittest.main()
