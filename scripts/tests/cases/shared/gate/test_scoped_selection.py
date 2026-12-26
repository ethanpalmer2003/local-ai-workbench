"""Test selection: the suite runs the classes a change can reach, and every class when it cannot tell."""

import ast
import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

from scripts.shared import code_changes
from scripts.shared import import_graph as graph_api
from scripts.tests import scoped_selection
from scripts.tests.shared.git_fixtures import git_answer
from scripts.tests.shared.paths import CasePaths


def _graph(edges: dict[str, tuple[str, ...]]) -> graph_api.ImportGraph:
    graph = graph_api.ImportGraph()
    graph.add_nodes_from(edges)
    graph.add_edges_from((name, target) for name, targets in edges.items() for target in targets)
    return graph


def _docs_edges() -> graph_api.ImportGraph:
    return _graph(
        {
            "scripts.review.checks.docs": (),
            "scripts.review.checks.links": ("scripts.review.checks.docs",),
            "scripts.tests.cases.review.checks.test_docs": ("scripts.review.checks.links",),
        }
    )


def _docs_kobold_edges() -> graph_api.ImportGraph:
    return _graph(
        {
            "scripts.review.checks.docs": (),
            "scripts.launchers.koboldcpp.kobold": (),
            "scripts.tests.cases.review.checks.test_docs": ("scripts.review.checks.docs",),
            "scripts.tests.cases.koboldcpp.test_kobold_options": ("scripts.launchers.koboldcpp.kobold",),
        }
    )


def _no_upstream(_root: Path | None) -> list[str]:
    from scripts.shared.file_sets import NoUpstreamError

    raise NoUpstreamError


class TestSelection(unittest.TestCase):
    def seams(
        self,
        *,
        edges: graph_api.ImportGraph | None = None,
        changed: bool | Callable[[str], bool] = True,
        hop_class_cap: int | None = None,
        sources: code_changes.TextSources | None = None,
    ) -> scoped_selection.SelectionSeams:
        def classify(paths: list[str], *_args: object, **_kwargs: object) -> list[str]:
            if callable(changed):
                return [path for path in paths if changed(path)]
            return list(paths) if changed else []

        empty = code_changes.TextSources(upstream=lambda *_args: {}, head=lambda *_args: {}, index=lambda *_args: {})
        return scoped_selection.SelectionSeams(
            paths_with_code_changes=classify,
            text_sources=sources or empty,
            import_graph=(lambda _root: edges) if edges is not None else None,
            hop_class_cap=hop_class_cap,
        )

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
            edges = graph_api.import_graph(root, git=lambda *_args, **_kwargs: listing)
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
            graph_api._find_affected_modules(edges, {"scripts.c"}, depth=graph_api.REACH_DEPTH),
            {"scripts.c", "scripts.b"},
        )
        self.assertEqual(
            graph_api._find_affected_modules(edges, {"scripts.c"}), {"scripts.c", "scripts.b", "scripts.a"}
        )

    def test_a_two_hop_dependent_is_in_scope_while_the_cap_allows_it(self):
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        chosen = scoped_selection.select_test_classes(
            (PointerTests,), change_set=["scripts/review/checks/docs.py"], seams=self.seams(edges=_docs_edges())
        )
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
        chosen = scoped_selection.select_test_classes(
            classes, change_set=["scripts/review/checks/docs.py"], seams=self.seams(edges=edges)
        )
        self.assertEqual(chosen.kept, classes, "three dependent classes are all under the cap")
        self.assertIn("3 hops", chosen.reason, "the fourth hop adds no module, so the walk stops there")

    def test_a_two_hop_dependent_is_dropped_once_the_cap_is_reached(self):
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        chosen = scoped_selection.select_test_classes(
            (PointerTests,),
            change_set=["scripts/review/checks/docs.py"],
            seams=self.seams(edges=_docs_edges(), hop_class_cap=0),
        )
        self.assertEqual(chosen.kept, (), "the cap leaves the two-hop dependent to the full run")

    def test_a_change_keeps_the_classes_that_import_it(self):
        from scripts.tests.cases.koboldcpp.test_kobold_options import KoboldOptionTests
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        groups = (PointerTests, KoboldOptionTests)
        chosen = scoped_selection.select_test_classes(
            groups, change_set=["scripts/review/checks/docs.py"], seams=self.seams(edges=_docs_kobold_edges())
        )
        self.assertEqual(chosen.kept, (PointerTests,))
        self.assertEqual(chosen.dropped, (KoboldOptionTests,))

    def test_the_launcher_block_is_in_the_graph_like_any_other_class(self):
        from scripts.tests.cases.suites.frameworks_smoke import DEFAULT_CLASSES, ProxyHTTP

        edges = _graph(
            {
                "scripts.launchers.speech.both.audiocpp.audiocpp_proxy": (),
                "scripts.tests.cases.suites.frameworks_smoke_proxy": (
                    "scripts.launchers.speech.both.audiocpp.audiocpp_proxy",
                ),
            }
        )
        seams = self.seams(edges=edges)
        kept = scoped_selection.select_test_classes(
            DEFAULT_CLASSES, change_set=["scripts/launchers/speech/both/audiocpp/audiocpp_proxy.py"], seams=seams
        )
        dropped = scoped_selection.select_test_classes(
            DEFAULT_CLASSES, change_set=["scripts/tools/maintenance/rename_path.py"], seams=seams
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

    def test_a_constant_change_selects_only_modules_that_reference_it(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            files = {
                "scripts/config/project_config.py": "SETTING = 1\n",
                "scripts/app/used.py": "from scripts.config import project_config as cfg\nVALUE = cfg.SETTING\n",
                "scripts/app/unrelated.py": "VALUE = 2\n",
                "scripts/tests/cases/test_used.py": "VALUE = 3\n",
                "scripts/tests/cases/test_other.py": "VALUE = 4\n",
            }
            for relative, source in files.items():
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source, encoding="utf-8")
            used = type("Used", (unittest.TestCase,), {"__module__": "scripts.tests.cases.test_used"})
            other = type("Other", (unittest.TestCase,), {"__module__": "scripts.tests.cases.test_other"})
            edges = _graph(
                {
                    "scripts.config.project_config": (),
                    "scripts.app.used": ("scripts.config.project_config",),
                    "scripts.app.unrelated": (),
                    "scripts.tests.cases.test_used": ("scripts.app.used",),
                    "scripts.tests.cases.test_other": ("scripts.app.unrelated",),
                }
            )
            sources = code_changes.TextSources(
                upstream=lambda paths, _root: {"scripts/config/project_config.py": "SETTING = 0\n"}
            )
            seams = self.seams(edges=edges, sources=sources)
            chosen = scoped_selection.select_test_classes(
                (used, other), change_set=["scripts/config/project_config.py"], root=root, seams=seams
            )
            self.assertEqual(chosen.kept, (used,))
            self.assertEqual(chosen.dropped, (other,))
            self.assertIn("Python constant change", chosen.reason)

    def test_manifest_paths_force_the_manifest_test_modules(self):
        self.assertEqual(scoped_selection.FULL_TRIGGERS, frozenset())
        chosen = scoped_selection.select_test_classes(
            (TestSelection,), change_set=["scripts/tests/run.py"], seams=self.seams()
        )
        self.assertEqual(chosen.kept, (TestSelection,))
        self.assertIn("manifest tests ran", chosen.reason)

    def test_a_lock_config_or_package_init_runs_no_class(self):
        """the package init is a code change here, so the reason is the missing module, not the tree."""
        for path in ("pyproject.toml", "uv.lock", "scripts/__init__.py"):
            with self.subTest(path=path):
                chosen = scoped_selection.select_test_classes((TestSelection,), change_set=[path], seams=self.seams())
                self.assertEqual(chosen.kept, ())
                self.assertEqual(chosen.reason, "non-module change only, nothing ran")

    def test_a_comment_edit_to_a_trigger_runs_nothing(self):
        chosen = scoped_selection.select_test_classes(
            (TestSelection,), change_set=["scripts/tests/scoped_selection.py"], seams=self.seams(changed=False)
        )
        self.assertEqual(chosen.kept, ())
        self.assertEqual(chosen.reason, "Python prose change only, nothing ran")

    def test_a_comment_edit_to_an_ordinary_module_runs_nothing(self):
        chosen = scoped_selection.select_test_classes(
            (TestSelection,), change_set=["scripts/shared/consent.py"], seams=self.seams(changed=False)
        )
        self.assertEqual(chosen.kept, ())
        self.assertEqual(chosen.reason, "Python prose change only, nothing ran")

    def test_a_module_with_unchanged_code_beside_a_document_runs_nothing(self):
        chosen = scoped_selection.select_test_classes(
            (TestSelection,),
            change_set=["scripts/shared/consent.py", "notes/TODO.md"],
            seams=self.seams(changed=lambda path: not path.endswith(".py")),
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
        chosen = scoped_selection.select_test_classes(
            (PointerTests,),
            change_set=["scripts/tests/run.py", "scripts/review/checks/docs.py"],
            seams=self.seams(edges=edges, changed=lambda path: path != "scripts/tests/run.py"),
        )
        self.assertEqual(chosen.kept, (PointerTests,))
        self.assertEqual(chosen.reason, "Python module change. 2 of 2 modules reachable")

    def test_a_deleted_module_keeps_every_class(self):
        chosen = scoped_selection.select_test_classes(
            (TestSelection,), change_set=["scripts/tools/removed.py"], seams=self.seams()
        )
        self.assertEqual(chosen.kept, (TestSelection,))
        self.assertEqual(chosen.reason, "Python file deleted, every class ran")

    def test_every_trigger_path_exists(self):
        for path in scoped_selection.FULL_TRIGGERS:
            with self.subTest(path=path):
                self.assertTrue((scoped_selection.project_cfg.BASE_DIR / path).is_file(), path)

    def test_constant_only_changes_name_assignments_and_function_changes_fall_back(self):
        self.assertEqual(code_changes._constant_changes("A = 1\nB = 2\n", "A = 1\nB = 3\n"), {"B"})
        self.assertIsNone(code_changes._constant_changes("def f():\n    return 1\n", "def f():\n    return 2\n"))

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
        chosen = scoped_selection.select_test_classes(
            groups, change_set=["scripts/review/checks/docs.py", "notes/TODO.md"], seams=self.seams(edges=edges)
        )
        self.assertEqual(chosen.kept, (PointerTests,))
        self.assertEqual(chosen.dropped, (KoboldOptionTests,))

    def test_an_empty_change_set_runs_no_class(self):
        chosen = scoped_selection.select_test_classes((TestSelection,), change_set=[])
        self.assertEqual(chosen.kept, ())
        self.assertEqual(chosen.reason, "no paths changed, nothing ran")

    def test_a_branch_without_an_upstream_runs_every_class(self):
        seams = scoped_selection.SelectionSeams(changed_since_upstream=_no_upstream)
        chosen = scoped_selection.select_test_classes((TestSelection,), seams=seams)
        self.assertEqual(chosen.kept, (TestSelection,))
        self.assertEqual(chosen.reason, "no upstream ref, every class ran")

    def test_all_keeps_every_class_and_never_asks_git(self):
        groups = (TestSelection,)
        asked: list[Path | None] = []

        def read(root: Path | None) -> list[str]:
            asked.append(root)
            raise AssertionError("git was asked")

        seams = scoped_selection.SelectionSeams(changed_since_upstream=read)
        self.assertEqual(scoped_selection.select_test_classes(groups, full=True, seams=seams).kept, groups)
        self.assertEqual(
            scoped_selection.select_test_classes(groups, full=True, seams=seams).reason, "--all given, every class ran"
        )
        self.assertEqual(asked, [])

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
        chosen = scoped_selection.select_test_classes(
            groups, change_set=["scripts/review/checks/docs.py"], seams=self.seams(edges=edges)
        )
        self.assertEqual(
            sorted(group.__name__ for group in (*chosen.kept, *chosen.dropped)),
            sorted(group.__name__ for group in groups),
        )
        self.assertEqual(set(chosen.kept) & set(chosen.dropped), set())

    def test_a_module_git_has_not_seen_still_reaches_its_importers(self):
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        edges = _graph({"scripts.tests.cases.review.checks.test_docs": ("scripts.review.checks.docs",)})
        chosen = scoped_selection.select_test_classes(
            (PointerTests,), change_set=["scripts/review/checks/docs.py"], seams=self.seams(edges=edges)
        )
        self.assertEqual(chosen.kept, (PointerTests,))

    def test_git_module_files_list_tracked_and_untracked_python_under_scripts(self):
        listing = "scripts/a.py\nscripts/b.md\nnotes/c.py\n"
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "scripts").mkdir()
            (root / "scripts" / "a.py").write_text("", encoding="utf-8")
            calls: list[tuple[tuple[str, ...], Path | None]] = []

            def git(*args: str, root: Path | None = None) -> str:
                calls.append((args, root))
                return listing

            self.assertEqual(graph_api._git_module_files(root, git=git), {"scripts.a": root / "scripts" / "a.py"})
        self.assertEqual(calls, [(("ls-files", "--cached", "--others", "--exclude-standard", "scripts"), root)])

    def test_the_graph_is_built_from_the_root_it_was_given(self):
        calls: list[Path | None] = []

        def git(*_args: str, root: Path | None = None) -> str:
            calls.append(root)
            return ""

        self.assertEqual(graph_api._git_module_files(Path("elsewhere"), git=git), {})
        self.assertEqual(calls, [Path("elsewhere")])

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
        chosen = scoped_selection.select_test_classes(
            (PointerTests, KoboldOptionTests),
            change_set=["scripts/review/checks/docs.py"],
            seams=self.seams(edges=edges),
        )
        reach = graph_api._find_affected_modules(edges, {"scripts.review.checks.docs"}, depth=graph_api.REACH_DEPTH)
        for group in chosen.dropped:
            self.assertNotIn(group.__module__, reach, group.__name__)

    def test_a_batch_edit_selects_the_launcher_wiring_test(self):
        """a class standing in for that module, because importing it here would add an edge to the graph."""
        target = type("BatLauncherWiring", (unittest.TestCase,), {"__module__": scoped_selection.BATCH_LAUNCHER_TEST})
        chosen = scoped_selection.select_test_classes(
            (target,),
            change_set=["bat/checks/test_all.bat"],
            seams=self.seams(edges=_graph({scoped_selection.BATCH_LAUNCHER_TEST: ()})),
        )
        self.assertEqual(chosen.kept, (target,))
        self.assertEqual(
            chosen.reason, "Python module change. 1 of 1 modules reachable; batch edit runs the launcher test"
        )

    def test_a_batch_edit_beside_a_prose_only_python_edit_still_selects_the_launcher_test(self):
        target = type("BatLauncherWiring", (unittest.TestCase,), {"__module__": scoped_selection.BATCH_LAUNCHER_TEST})
        chosen = scoped_selection.select_test_classes(
            (target,),
            change_set=["scripts/shared/consent.py", "bat/checks/test_all.bat"],
            seams=self.seams(edges=_graph({scoped_selection.BATCH_LAUNCHER_TEST: ()}), changed=False),
        )
        self.assertEqual(chosen.kept, (target,))
        self.assertIn("batch edit runs the launcher test", chosen.reason)

    def test_a_bug_target_edit_selects_the_bug_hunt_test(self):
        """A BugHunt double names its module without importing the real test graph."""
        target = type("BugHunt", (unittest.TestCase,), {"__module__": scoped_selection.BUG_HUNT_TEST})
        chosen = scoped_selection.select_test_classes(
            (target,),
            change_set=["scripts/shared/staleness.py"],
            seams=self.seams(edges=_graph({scoped_selection.BUG_HUNT_TEST: ()})),
        )
        self.assertEqual(chosen.kept, (target,))
        self.assertIn("bug target change runs the bug-hunt test", chosen.reason)

    def test_an_entry_edit_selects_the_entry_help_test(self):
        """An EntryHelp double names its module without importing the real test graph."""
        target = type("EntryHelp", (unittest.TestCase,), {"__module__": scoped_selection.ENTRY_HELP_TEST})
        chosen = scoped_selection.select_test_classes(
            (target,),
            change_set=["scripts/launchers/llamacpp/language_practice.py"],
            seams=self.seams(edges=_graph({scoped_selection.ENTRY_HELP_TEST: ()})),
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
        chosen = scoped_selection.select_test_classes(
            (PointerTests,),
            change_set=["scripts/review/checks/docs.py", "notes/TODO.md"],
            seams=self.seams(edges=edges),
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
        staged_calls: list[Path | None] = []
        code_calls: list[tuple[list[str], Path | None, bool]] = []

        def read_staged(root: Path | None) -> list[str]:
            staged_calls.append(root)
            return ["scripts/review/checks/docs.py"]

        def classify(paths: list[str], root: Path | None = None, *, staged: bool = False) -> list[str]:
            code_calls.append((paths, root, staged))
            return ["scripts/review/checks/docs.py"]

        seams = scoped_selection.SelectionSeams(
            staged_since_head=read_staged,
            paths_with_code_changes=classify,
            text_sources=code_changes.TextSources(
                upstream=lambda *_args: {}, head=lambda *_args: {}, index=lambda *_args: {}
            ),
            import_graph=lambda _root: edges,
        )
        chosen = scoped_selection.select_test_classes((PointerTests,), mode="staged", seams=seams)
        self.assertEqual(staged_calls, [None])
        self.assertEqual(code_calls, [(["scripts/review/checks/docs.py"], None, True)])
        self.assertEqual(chosen.kept, (PointerTests,))

    def test_uncommitted_mode_reads_the_working_set(self):
        calls: list[Path | None] = []

        def read(root: Path | None) -> list[str]:
            calls.append(root)
            return ["notes/TODO.md"]

        seams = scoped_selection.SelectionSeams(changed_since_head=read)
        chosen = scoped_selection.select_test_classes((TestSelection,), mode="uncommitted", seams=seams)
        self.assertEqual(calls, [None])
        self.assertEqual(chosen.kept, ())
        self.assertEqual(chosen.reason, "non-module change only, nothing ran")

    def test_unpushed_mode_without_an_upstream_runs_every_class(self):
        seams = scoped_selection.SelectionSeams(changed_since_upstream=_no_upstream)
        chosen = scoped_selection.select_test_classes((TestSelection,), mode="unpushed", seams=seams)
        self.assertEqual(chosen.kept, (TestSelection,))
        self.assertEqual(chosen.reason, "no upstream ref, every class ran")


class AffectedClassTests(unittest.TestCase):
    def test_manifest_and_deleted_paths_keep_their_forced_classes(self):
        name = f"{TestSelection.__module__}.{TestSelection.__qualname__}"
        self.assertEqual(scoped_selection.affected_class_names((TestSelection,), ["scripts/tests/run.py"]), {name})
        self.assertEqual(scoped_selection.affected_class_names((TestSelection,), ["scripts/tools/removed.py"]), {name})

    def test_later_python_paths_reach_only_their_importers(self):
        from scripts.tests.cases.koboldcpp.test_kobold_options import KoboldOptionTests
        from scripts.tests.cases.review.checks.test_docs import PointerTests

        seams = scoped_selection.SelectionSeams(import_graph=lambda _root: _docs_kobold_edges())
        names = scoped_selection.affected_class_names(
            (PointerTests, KoboldOptionTests), ["scripts/review/checks/docs.py"], seams=seams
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

    def _stamp(self, stamp: Path, tree: str, classes: list[type[unittest.TestCase]], changed: list[str]) -> None:
        from scripts.tests import run

        seams = run.StampSeams(stamp_path=lambda: stamp, git_text_or_none=lambda *_args, **_kwargs: tree)
        run.write_suite_stamp(classes, changed, seams=seams)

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
        from scripts.tests import run

        affected_calls: list[tuple[list[type[unittest.TestCase]], list[str]]] = []

        def affected(test_classes: list[type[unittest.TestCase]], later: list[str]) -> set[str]:
            affected_calls.append((test_classes, later))
            return set(invalidated or ())

        seams = run.StampSeams(
            stamp_path=lambda: stamp,
            git_text_or_none=git_answer(commits, head_tree),
            changed_since_head=lambda: list(uncommitted or []),
            affected_class_names=affected,
        )
        reused = run.committed_classes(changed, classes, seams=seams)
        return reused, affected_calls

    def test_a_green_commit_stamp_is_reused_for_the_same_tree_and_paths(self):
        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            self._stamp(stamp, "abc", [self.One], ["notes/TODO.md"])
            reused, _affected = self._run(
                stamp, [("c1", "abc", ["notes/TODO.md"])], ["notes/TODO.md"], classes=(self.One,)
            )
        self.assertEqual(reused, {self._name(self.One)})

    def test_the_push_fast_path_requires_green_stamps_for_every_commit(self):
        from scripts.tests import run

        with CasePaths(__file__).temporary_directory() as folder:
            stamp = Path(folder) / "suite-stamp.json"
            self._stamp(stamp, "abc", [self.One], ["scripts/a.py"])
            commits = [("c1", "abc", ["scripts/a.py"])]
            seams = run.StampSeams(
                stamp_path=lambda: stamp, git_text_or_none=git_answer(commits, "abc"), changed_since_head=lambda: []
            )
            self.assertTrue(run._push_stamps_cover(["scripts/a.py"], seams=seams))
            self.assertFalse(run._push_stamps_cover(["scripts/b.py"], seams=seams))
            dirty = run.StampSeams(
                stamp_path=lambda: stamp,
                git_text_or_none=git_answer(commits, "abc"),
                changed_since_head=lambda: ["notes/OTHER.md"],
            )
            self.assertFalse(run._push_stamps_cover(["scripts/a.py"], seams=dirty))
            self._stamp(stamp, "t2", [self.Two], ["scripts/b.py"])
            multiple = run.StampSeams(
                stamp_path=lambda: stamp,
                git_text_or_none=git_answer([("c1", "abc", ["scripts/a.py"]), ("c2", "t2", ["scripts/b.py"])], "t2"),
                changed_since_head=lambda: [],
            )
            self.assertTrue(run._push_stamps_cover(["scripts/a.py", "scripts/b.py"], seams=multiple))
            self.assertFalse(run._push_stamps_cover(["scripts/a.py"], seams=multiple))
            missing = run.StampSeams(
                stamp_path=lambda: stamp,
                git_text_or_none=git_answer(
                    [("c1", "abc", ["scripts/a.py"]), ("c2", "t2", ["scripts/b.py"]), ("c3", "t3", ["scripts/c.py"])],
                    "t3",
                ),
                changed_since_head=lambda: [],
            )
            self.assertFalse(run._push_stamps_cover(["scripts/a.py", "scripts/b.py", "scripts/c.py"], seams=missing))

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
        self.assertEqual(affected, [([self.One, self.Two], ["notes/b.md"])])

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

    def test_suite_runner_gets_only_forwarded_arguments(self):
        from scripts.tests import run

        seen: list[list[str]] = []
        original = list(sys.argv)

        def fake_main(*, extra_classes, reason):
            seen.append(list(sys.argv))
            return 0

        with patch("scripts.tests.cases.suites.frameworks_smoke.main", fake_main):
            invocation = run._invocation(["--commit", "--all"])
            self.assertEqual(run._run_classes(invocation, (), "reason"), 0)
        self.assertEqual(seen, [[original[0], "--all"]])
        self.assertEqual(sys.argv, original)


if __name__ == "__main__":
    unittest.main()
