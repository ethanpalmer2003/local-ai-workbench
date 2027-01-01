"""The folder rule: one file and nothing else fails, a sparse folder is only a merge candidate."""

import unittest
from pathlib import Path

from src.review.audit import inventory_code
from src.tests.shared.paths import CasePaths


def folder(directory: str, files: int, subdirectories: int, inits: int = 0) -> inventory_code.FolderRecord:
    """One inventory row, shaped the way `repository_inventory` builds it."""
    return {
        "directory": directory,
        "files": files + inits,
        "rule_files": files,
        "subdirectories": subdirectories,
        "items": files + inits + subdirectories,
        "markdown_files": 0,
        "python_modules": 0,
    }


class SourceInventoryTests(unittest.TestCase):
    def test_inventory_counts_ui_source_suffixes(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder) / "workspace"
            source = root / "src" / "ui"
            source.mkdir(parents=True)
            (source / "app.js").write_text("const a = 1;\n", encoding="utf-8")
            (source / "app.cjs").write_text("module.exports = 1;\n", encoding="utf-8")
            (source / "page.html").write_text("<p>x</p>\n", encoding="utf-8")
            (source / "style.css").write_text("p { color: red; }\n", encoding="utf-8")
            (source / "module.py").write_text("VALUE = 1\n", encoding="utf-8")
            rows = inventory_code.repository_inventory(root).source_files
        self.assertEqual({row["type"] for row in rows}, {"js", "cjs", "html", "css", "py"})

    def test_file_length_rule_covers_ui_and_has_no_baseline_exception(self):
        rows = [
            {"path": "src/ui/app.js", "type": "js", "lines": inventory_code.MAX_FILE_LINES + 10},
            {"path": "src/ui/page.html", "type": "html", "lines": inventory_code.WARN_FILE_LINES + 10},
        ]
        ends = inventory_code.file_lengths(rows)
        self.assertEqual(ends.over, [rows[0]])
        self.assertEqual(ends.long, [rows[1]])


class FolderRuleTests(unittest.TestCase):
    def test_a_folder_holding_one_file_and_nothing_else_fails(self):
        ends = inventory_code.folder_validation([folder("src/tests/retired", 1, 0)])
        self.assertEqual([item["directory"] for item in ends.single], ["src/tests/retired"])

    def test_a_folder_that_groups_subdirectories_is_not_a_single_file_folder(self):
        ends = inventory_code.folder_validation(
            [folder(".agents/skills", 0, 4), folder("src/tests/cases", 1, 11), folder("cases/personal", 0, 1)]
        )
        self.assertEqual(ends.single, [])

    def test_the_skill_loader_lays_out_one_folder_per_skill(self):
        ends = inventory_code.folder_validation([folder(".agents/skills/custom/docs-writing", 1, 0)])
        self.assertEqual(ends.single, [])

    def test_a_harness_locale_bundle_may_hold_one_file(self):
        ends = inventory_code.folder_validation([folder("harness/auto-rag/locale", 1, 0)])
        self.assertEqual(ends.single, [])

    def test_an_os_area_may_hold_one_platform_file(self):
        ends = inventory_code.folder_validation(
            [folder("src/launchers/runtime/linux", 1, 0), folder("docs/linux", 1, 0)]
        )
        self.assertEqual(ends.single, [])

    def test_a_package_init_is_not_counted(self):
        ends = inventory_code.folder_validation([folder("src/launchers/asr/speechcpp", 1, 0, inits=1)])
        self.assertEqual([item["directory"] for item in ends.single], ["src/launchers/asr/speechcpp"])

    def test_a_folder_wrapping_one_subfolder_is_a_chain(self):
        ends = inventory_code.folder_validation(
            [folder("src/tests/notes/asr", 0, 1), folder("src/tests/notes", 3, 1), folder("src/tests/cases", 1, 11)]
        )
        self.assertEqual([item["directory"] for item in ends.chained], ["src/tests/notes/asr"])
        self.assertEqual(ends.single, [])

    def test_two_to_three_files_stay_a_merge_candidate(self):
        ends = inventory_code.folder_validation([folder("src/config/models", 3, 0)])
        self.assertEqual([item["directory"] for item in ends.small], ["src/config/models"])
        self.assertEqual(ends.single, [])

    def test_more_than_twenty_files_fails(self):
        ends = inventory_code.folder_validation([folder("src/tests/cases/review", 21, 0)])
        self.assertEqual([item["directory"] for item in ends.crowded], ["src/tests/cases/review"])

    def test_a_shell_mirror_counts_as_the_same_entry_point_as_its_batch(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder) / "workspace"
            checks = root / "scripts" / "windows" / "checks"
            checks.mkdir(parents=True)
            for index in range(12):
                (checks / f"entry{index}.bat").write_text("@echo off\n", encoding="utf-8")
                (checks / f"entry{index}.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            (checks / "lonely.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            rows = {item["directory"]: item for item in inventory_code.repository_inventory(root).folders}
            self.assertEqual(rows["scripts/windows/checks"]["files"], 25)
            self.assertEqual(rows["scripts/windows/checks"]["rule_files"], 13)
            self.assertEqual(inventory_code.folder_validation(list(rows.values())).crowded, [])

    def test_framework_layout_containers_report_a_single_child_wrapper(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder) / "workspace"
            wrapper = root / "frameworks" / "llm" / "llamacpp" / "rocm"
            leaf = wrapper / "lemonade"
            leaf.mkdir(parents=True)
            (root / "frameworks" / "llm" / "llamacpp" / "source").mkdir()
            (leaf / "llama-server.exe").write_bytes(b"exe")
            rows = inventory_code._framework_layout_rows(root, ["llm/llamacpp/rocm/lemonade"])
            by_directory = {row["directory"]: row for row in rows}
            self.assertEqual(by_directory["frameworks/llm/llamacpp/rocm"]["subdirectories"], 1)
            self.assertNotIn("frameworks/llm/llamacpp/rocm/lemonade", by_directory)
            ends = inventory_code.folder_validation(rows)
            self.assertIn("frameworks/llm/llamacpp/rocm", [row["directory"] for row in ends.chained])

    def test_framework_layout_ignores_repeating_caches(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder) / "workspace"
            parent = root / "frameworks" / "llm"
            (parent / "tool").mkdir(parents=True)
            (parent / "node_modules").mkdir()
            (parent / ".venv-old").mkdir()
            rows = {row["directory"]: row for row in inventory_code._framework_layout_rows(root, ["llm/tool"])}
            self.assertEqual(rows["frameworks/llm"]["subdirectories"], 1)


class WorkspaceTotalTests(unittest.TestCase):
    def test_the_evidence_tree_is_named_apart_from_source(self):
        """runtime state sits under runs, which is its own evidence tree."""
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder) / "workspace"
            (root / "src").mkdir(parents=True)
            (root / "src" / "our_module.py").write_text("x = 1\n", encoding="utf-8")
            (root / "runs" / "state").mkdir(parents=True)
            (root / "runs" / "state" / "run.log").write_text("log\n", encoding="utf-8")
            (root / "docs").mkdir()
            (root / "README.md").write_text("readme\n", encoding="utf-8")
            totals = inventory_code._workspace_totals(root, owned=set())
            rows = {item.tree: item for item in totals}
            self.assertEqual(rows["src"].files, 1)
            self.assertEqual(rows["src"].kind, "our source")
            self.assertEqual(rows["runs/state"].files, 1)
            self.assertEqual(rows["runs/state"].kind, "run evidence")
            self.assertEqual(rows["(root files)"].files, 1)
            self.assertEqual(sum(item.files for item in totals), 3)

    def test_an_installed_tree_and_a_weight_tree_are_named_by_what_they_hold(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder) / "workspace"
            for name, payload in (("frameworks", "engine.exe"), ("data", "weights.gguf")):
                (root / name).mkdir(parents=True)
                (root / name / payload).write_bytes(b"x" * 10)
            rows = {item.tree: item for item in inventory_code._workspace_totals(root, owned=set())}
            self.assertEqual((rows["frameworks"].kind, rows["frameworks"].bytes), ("installs", 10))
            self.assertEqual((rows["data"].kind, rows["data"].bytes), ("weights", 10))

    def test_a_file_past_the_section_prompt_is_named(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder) / "src"
            (root / "pkg").mkdir(parents=True)
            (root / "pkg" / "crowded.py").write_text("# --- one ---\n" * 7 + "VALUE = 1\n", encoding="utf-8")
            (root / "pkg" / "calm.py").write_text("# --- one ---\n" * 2 + "VALUE = 1\n", encoding="utf-8")
            prompts = inventory_code._section_group_prompts(root)
        self.assertEqual(prompts, [("pkg/crowded.py", 7)])

    def test_the_report_shares_add_up_to_the_whole_folder(self):
        rows = [
            inventory_code.TreeTotal("frameworks", "installs", 75, 3 * 1024**3),
            inventory_code.TreeTotal("src", "our source", 25, 1024**3),
        ]
        text = "\n".join(inventory_code._workspace_report(rows, tracked=40))
        self.assertIn("| frameworks | installs | 75 | 0 | 0 | 0 | 75.0 | 3.00 | 75.0 |", text)
        self.assertIn("40 tracked files", text)


if __name__ == "__main__":
    unittest.main()
