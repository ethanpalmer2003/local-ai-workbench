"""Structure checks that read documents: basename casing, root placement and the short-document review list."""

import unittest
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.review.checks import docs, docs_duplicates, docs_policy
from scripts.review.checks.prose import list_runs

BASE = Path(project_cfg.BASE_DIR)


class MarkdownNameTests(unittest.TestCase):
    def test_tool_required_names_and_uppercase_basenames_pass(self):
        for name in ("README.md", "AGENTS.md", "SKILL.md", "CHECKS.md", "CAPABILITIES-NOTES.md"):
            with self.subTest(name=name):
                self.assertEqual(docs._markdown_name_issues(BASE / name), [])

    def test_a_lowercase_basename_is_reported(self):
        issues = docs._markdown_name_issues(BASE / "notes" / "lower-case-notes.md")
        self.assertEqual(len(issues), 1)
        self.assertIn("Markdown basename must be uppercase", issues[0])


class RootDocumentTests(unittest.TestCase):
    def test_readme_and_agents_are_the_only_allowed_root_documents(self):
        for name in ("README.md", "AGENTS.md"):
            with self.subTest(name=name):
                self.assertIn(name, docs.ROOT_MARKDOWN_ALLOWED)

    def test_a_document_outside_the_allowed_pair_is_reported(self):
        stray = BASE / "STRAY.md"
        stray.write_text("# Stray\n\nA document that belongs under notes.\n", encoding="utf-8")
        try:
            issues = docs._root_document_issues()
        finally:
            stray.unlink()
        self.assertEqual(len(issues), 1)
        self.assertIn("STRAY.md", issues[0])

    def test_a_clean_root_reports_nothing(self):
        self.assertEqual(docs._root_document_issues(), [])


class RoleTests(unittest.TestCase):
    def test_lists_are_uncapped_and_prose_keeps_its_cap(self):
        """an agent rule that is prose still keeps the medium cap."""
        for relative in (
            "notes/TODO.md",
            "notes/OPEN-QUESTIONS-RESOLVED.md",
            "notes/UPSTREAM-INDEX.md",
            "notes/RETIRED.md",
            "scripts/tests/notes/STATUS-INDEX.md",
            "scripts/tests/notes/OUTCOMES.md",
            ".agents/skills/custom/failure-modes/SKILL.md",
            ".agents/rules/RESTRICTIONS.md",
        ):
            with self.subTest(relative=relative):
                path = BASE / relative
                text = path.read_text(encoding="utf-8") if path.is_file() else ""
                self.assertIsNone(docs._markdown_budget(relative, text))
        self.assertEqual(docs._markdown_budget("README.md"), 1000)
        self.assertEqual(docs._markdown_budget(".agents/rules/CODE.md"), 700)

    def test_known_homes_claim_their_role(self):
        cases = {
            "AGENTS.md": "hub",
            ".agents/skills/custom/docs-writing/SKILL.md": "agent rule",
            ".agents/rules/CHECKS.md": "agent rule",
            ".agents/rules/CODE.md": "agent rule",
            "notes/TODO.md": "running list",
            "notes/RETIRED.md": "running list",
            "notes/REVIEWS.md": "review record",
            "notes/ONBOARDING.md": "note",
            "scripts/tests/notes/STATUS-INDEX.md": "running list",
            "scripts/tests/notes/GENERATED-CAPABILITY-MATRIX.md": "generated page",
            "scripts/config/notes/GENERATED-LANGUAGE-MATRIX.md": "generated page",
            "scripts/config/comfyui/TUNING.md": "component guide",
            "scripts/config/comfyui/README.md": "hub",
            "scripts/config/llamacpp/windows/HRX.md": "component guide",
            "harness/guard-launcher-scripts/DETAIL.md": "component guide",
            "harness/COVERAGE.md": "component guide",
            "harness/README.md": "hub",
        }
        for relative, role in cases.items():
            with self.subTest(relative=relative):
                self.assertEqual(docs.document_role(relative), role)

    def test_a_running_list_beside_a_component_is_reported(self):
        issues = docs._role_issues([BASE / "scripts/config/TODO.md"])
        self.assertEqual(len(issues), 1, issues)
        self.assertIn("notes root", issues[0])

    def test_a_tuning_document_outside_a_component_is_reported(self):
        issues = docs._role_issues([BASE / "notes/TUNING.md"])
        self.assertEqual(len(issues), 1, issues)
        self.assertIn("component folder", issues[0])

    def test_a_document_with_no_known_role_is_reported(self):
        issues = docs._role_issues([BASE / "docs/UNCLASSIFIED.md"])
        self.assertEqual(len(issues), 1, issues)
        self.assertIn("no document role", issues[0])

    def test_the_prose_roles_carry_a_cap(self):
        cases = {
            "AGENTS.md": 1000,
            "scripts/config/comfyui/README.md": 1000,
            "scripts/tests/notes/GENERATED-CAPABILITY-MATRIX.md": 1400,
            "notes/REVIEWS.md": 700,
            "scripts/config/comfyui/TUNING.md": 700,
            ".agents/rules/CHECKS.md": 700,
        }
        for relative, cap in cases.items():
            with self.subTest(relative=relative):
                self.assertEqual(docs._markdown_budget(relative), cap)

    def test_a_policy_number_outside_its_owner_is_reported(self):
        issues = docs._policy_number_issues("notes/OTHER.md", "The gate stays at McCabe 10.")
        self.assertTrue(any("McCabe" in issue for issue in issues), issues)
        self.assertEqual(docs._policy_number_issues(".agents/rules/CODE.md", "McCabe complexity 10"), [])

    def test_uncapped_entries_and_cells_are_capped_at_thirty_words(self):
        long_entry = "- " + " ".join(["word"] * 31) + "\n"
        issues = docs._entry_issues("notes/TODO.md", long_entry)
        self.assertEqual(len(issues), 1)
        self.assertIn("entry has 31 words, limit 30", issues[0])
        self.assertEqual(docs._entry_issues("notes/OTHER.md", long_entry), [])
        row = "| A | " + " ".join(["word"] * 31) + " |\n"
        cell_issues = docs._entry_issues(".agents/skills/custom/failure-modes/SKILL.md", "<!-- uncapped -->\n" + row)
        self.assertTrue(any("table cell has 31 words, limit 30" in issue for issue in cell_issues), cell_issues)

    def test_near_cap_detection_covers_ninety_percent_and_excludes_over_cap(self):
        self.assertTrue(docs._near_cap(630, 700))
        self.assertFalse(docs._near_cap(629, 700))
        self.assertTrue(docs._near_cap(700, 700))
        self.assertFalse(docs._near_cap(701, 700))
        self.assertFalse(docs._near_cap(10, None))

    def test_documented_caps_match_the_gate(self):
        self.assertEqual(docs._cap_table_issues(), [])


class RetiredNameTests(unittest.TestCase):
    def test_the_log_is_allowed_and_a_retired_name_elsewhere_is_reported(self):
        log = project_cfg.NOTES_DIR / "RETIRED.md"
        self.assertTrue(log.is_file())
        self.assertEqual(docs._retired_name_issues([log]), [])
        probe = project_cfg.NOTES_DIR / "RETIRED-PROBE.md"
        probe.write_text("# Probe\n\nUnsloth's fork is listed here.\n", encoding="utf-8")
        try:
            issues = docs._retired_name_issues([probe])
        finally:
            probe.unlink()
        self.assertEqual(len(issues), 1, issues)
        self.assertIn("notes/RETIRED.md", issues[0])


class PointerTests(unittest.TestCase):
    def test_pointers_count_markdown_targets_and_separate_other_links(self):
        folder = project_cfg.TEST_OUTPUT_DIR / "pointer-fixture"
        folder.mkdir(parents=True, exist_ok=True)
        source, target = folder / "SOURCE.md", folder / "TARGET.md"
        source.write_text(
            "# Source\n\n[Target](TARGET.md) and [Target again](TARGET.md) and [web](https://example.com) "
            "and [code](../x.py) and [evidence](../output/thing/REPORT.md).\n",
            encoding="utf-8",
        )
        target.write_text("# Target\n\nNo outgoing links.\n", encoding="utf-8")
        try:
            stats = docs._pointer_stats([source, target], tracked=lambda _path: True)
        finally:
            source.unlink()
            target.unlink()
            folder.rmdir()
        key = target.relative_to(BASE).as_posix()
        self.assertEqual(stats["external"], 1)
        self.assertEqual(stats["other"], 1)
        self.assertEqual(stats["targets"][key], 2)
        self.assertEqual(stats["sources"][source.relative_to(BASE).as_posix()], 3)
        self.assertIn((source.relative_to(BASE).as_posix(), key), stats["duplicates"])
        self.assertEqual(len(stats["untracked"]), 1)
        self.assertIn(source.relative_to(BASE).as_posix(), stats["unlinked"])


class SkillFrontmatterTests(unittest.TestCase):
    def test_valid_skill_frontmatter_passes(self):
        text = "---\nname: demo\ndescription: Use when testing a skill.\n---\n\n# Demo\n"
        self.assertEqual(docs.skill_frontmatter_issues(".agents/skills/custom/demo/SKILL.md", text), [])

    def test_a_collapsed_name_and_description_is_reported(self):
        text = "---\nname: demo description: Use when testing.\nfolded line\n---\n\n# Demo\n"
        issues = docs.skill_frontmatter_issues(".agents/skills/custom/demo/SKILL.md", text)
        self.assertTrue(any("name line and description line" in issue for issue in issues), issues)
        self.assertTrue(any("each key on its own line" in issue for issue in issues), issues)

    def test_a_missing_description_is_reported(self):
        text = "---\nname: demo\n---\n\n# Demo\n"
        issues = docs.skill_frontmatter_issues(".agents/skills/custom/demo/SKILL.md", text)
        self.assertTrue(any("one description line" in issue for issue in issues), issues)

    def test_other_markdown_files_are_not_checked_as_skills(self):
        self.assertEqual(docs.skill_frontmatter_issues("notes/README.md", "# Notes\n"), [])


class LinkTests(unittest.TestCase):
    def _fixture(self, body: str) -> Path:
        folder = project_cfg.TEST_OUTPUT_DIR / "link-fixture"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "LINKED.md"
        path.write_text(body, encoding="utf-8")
        return path

    def test_a_link_into_an_untracked_path_is_reported(self):
        path = self._fixture("# Linked\n\n[Report](../output/run/REPORT.md)\n")
        try:
            issues = docs._markdown_issues(path, path.read_text(encoding="utf-8"))
        finally:
            path.unlink()
            path.parent.rmdir()
        self.assertTrue(any("untracked" in issue for issue in issues), issues)

    def test_a_link_to_a_present_but_untracked_file_is_reported(self):
        """the file exists for this checkout but a clone has no copy, so the pointer would be dead."""
        path = self._fixture("# Linked\n\n[Itself](LINKED.md)\n")
        try:
            issues = docs._markdown_issues(path, path.read_text(encoding="utf-8"), tracked=lambda _path: False)
        finally:
            path.unlink()
            path.parent.rmdir()
        self.assertTrue(any("untracked" in issue for issue in issues), issues)

    def test_a_tracked_neighbour_link_resolves(self):
        path = self._fixture("# Linked\n\n[Itself](LINKED.md)\n")
        try:
            issues = docs._markdown_issues(path, path.read_text(encoding="utf-8"), tracked=lambda _path: True)
        finally:
            path.unlink()
            path.parent.rmdir()
        self.assertEqual(issues, [])

    def test_link_format_must_be_relative_with_forward_slashes(self):
        cases = {
            "absolute": "[Notes](D:/work/repo/notes/TODO.md)",
            "rooted": "[Notes](/notes/TODO.md)",
            "backslash": "[Notes](..\\notes/TODO.md)",
            "space": "[Notes](../notes/TO DO.md)",
            "scheme": "[Notes](file:///D:/work/repo/notes/TODO.md)",
        }
        for name, link in cases.items():
            with self.subTest(name=name):
                path = self._fixture(f"# Linked\n\n{link}\n")
                try:
                    issues = docs._markdown_issues(path, path.read_text(encoding="utf-8"))
                finally:
                    path.unlink()
                    path.parent.rmdir()
                self.assertTrue(issues, name)

    def test_a_documented_module_must_exist(self):
        path = self._fixture("# Linked\n\nRun `python -m scripts.review.gone` first.\n")
        try:
            issues = docs._markdown_issues(path, path.read_text(encoding="utf-8"))
        finally:
            path.unlink()
            path.parent.rmdir()
        self.assertTrue(any("missing module" in issue for issue in issues), issues)

    def test_a_documented_module_that_exists_is_clean(self):
        path = self._fixture("# Linked\n\nRun `python -m scripts.review.checks.docs` first.\n")
        try:
            issues = docs._markdown_issues(path, path.read_text(encoding="utf-8"))
        finally:
            path.unlink()
            path.parent.rmdir()
        self.assertEqual(issues, [])


class ModelNameTests(unittest.TestCase):
    def _fixture(self, text: str) -> Path:
        folder = project_cfg.TEST_OUTPUT_DIR / "model-name-fixture"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "NAMED.md"
        path.write_text(text, encoding="utf-8")
        return path

    def test_a_label_in_a_document_is_reported(self):
        label = next(model.label for model in model_cfg.MODELS if len(model.label) >= 6)
        path = self._fixture(f"# Named\n\nRun `{label}` before the check.\n")
        try:
            issues = docs._model_name_issues([path])
        finally:
            path.unlink()
            path.parent.rmdir()
        self.assertEqual(len(issues), 1)
        self.assertIn(label, issues[0])

    def test_a_role_reference_is_clean(self):
        path = self._fixture("# Role\n\nThe whisper.cpp turbo entry in the catalog speaks first.\n")
        try:
            self.assertEqual(docs._model_name_issues([path]), [])
        finally:
            path.unlink()
            path.parent.rmdir()

    def test_catalog_quantized_guide_and_dated_evidence_are_skipped(self):
        for relative in (
            "scripts/config/models/README.md",
            "scripts/config/sdcpp/QUANTIZED.md",
            "notes/REVIEWS.md",
            "scripts/tests/notes/OUTCOMES.md",
        ):
            with self.subTest(relative=relative):
                self.assertTrue(docs_policy._model_names_skipped(relative))
        for relative in ("scripts/config/sdcpp/README.md", "scripts/launchers/asr/README.md"):
            with self.subTest(relative=relative):
                self.assertFalse(docs_policy._model_names_skipped(relative))


class GeneratedPageTests(unittest.TestCase):
    header = "Generated by `python -m scripts.tools.reporting.language_matrix`; do not edit by hand."

    def test_a_named_and_documented_page_passes(self):
        self.assertEqual(
            docs._generated_page_issues("scripts/config/notes/GENERATED-LANGUAGE-MATRIX.md", self.header), []
        )

    def test_a_generated_name_without_the_header_is_reported(self):
        issues = docs._generated_page_issues("scripts/config/notes/GENERATED-LANGUAGE-MATRIX.md", "# Title")
        self.assertIn("name the command", issues[0])

    def test_a_header_on_another_name_is_reported(self):
        issues = docs._generated_page_issues("scripts/config/notes/LANGUAGE-MATRIX.md", self.header)
        self.assertIn("rename it GENERATED-<NAME>.md", issues[0])

    def test_a_header_naming_a_missing_module_is_reported(self):
        text = "Generated by `python -m scripts.nowhere.matrix`; do not edit by hand."
        issues = docs._generated_page_issues("scripts/config/notes/GENERATED-NOWHERE.md", text)
        self.assertIn("not an importable module", issues[0])

    def test_a_command_with_arguments_is_accepted(self):
        text = "Generated by `python -m scripts.review.audit.inventory_code --complexity-debt`; do not edit by hand."
        self.assertEqual(docs._generated_page_issues("scripts/review/GENERATED-DEBT.md", text), [])


class HubSiblingTests(unittest.TestCase):
    def _folder(self) -> Path:
        folder = project_cfg.TEST_OUTPUT_DIR / "hub-sibling-fixture"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _pair(self, hub_text: str) -> tuple[Path, Path]:
        folder = self._folder()
        hub, sibling = folder / "README.md", folder / "SIBLING.md"
        hub.write_text(hub_text, encoding="utf-8")
        sibling.write_text("# Sibling\n", encoding="utf-8")
        return hub, sibling

    def _clean(self, *paths: Path) -> None:
        for path in paths:
            path.unlink()
        paths[0].parent.rmdir()

    def test_a_hub_that_names_its_sibling_passes(self):
        hub, sibling = self._pair("# Hub\n\n[A sibling](SIBLING.md)\n")
        try:
            self.assertEqual(docs._hub_sibling_issues([hub, sibling]), [])
        finally:
            self._clean(hub, sibling)

    def test_a_sibling_link_with_an_anchor_still_names_it(self):
        hub, sibling = self._pair("# Hub\n\n[A sibling](SIBLING.md#usage)\n")
        try:
            self.assertEqual(docs._hub_sibling_issues([hub, sibling]), [])
        finally:
            self._clean(hub, sibling)

    def test_a_sibling_the_hub_omits_is_reported(self):
        hub, sibling = self._pair("# Hub\n\nNothing points at the sibling.\n")
        try:
            issues = docs._hub_sibling_issues([hub, sibling])
        finally:
            self._clean(hub, sibling)
        self.assertEqual(len(issues), 1)
        self.assertIn("SIBLING.md", issues[0])

    def test_a_sentence_duplicated_across_files_is_reported(self):
        folder = self._folder()
        first, second = folder / "FIRST.md", folder / "SECOND.md"
        sentence = "The quick brown fox jumps over the lazy dog repeatedly.\n"
        first.write_text(f"# First\n\n{sentence}", encoding="utf-8")
        second.write_text(f"# Second\n\n{sentence}", encoding="utf-8")
        try:
            issues = docs_duplicates.duplicate_sentence_issues([first, second])
        finally:
            self._clean(first, second)
        self.assertEqual(len(issues), 1)
        self.assertIn("sentence duplicates", issues[0])

    def test_a_table_cell_sentence_duplicated_across_files_is_reported(self):
        folder = self._folder()
        first, second = folder / "FIRST.md", folder / "SECOND.md"
        sentence = "The quick brown fox jumps over the lazy dog repeatedly."
        first.write_text(f"# First\n\n| Rule |\n| --- |\n| {sentence} |\n", encoding="utf-8")
        second.write_text(f"# Second\n\n- {sentence}\n", encoding="utf-8")
        try:
            issues = docs_duplicates.duplicate_sentence_issues([first, second])
        finally:
            self._clean(first, second)
        self.assertEqual(len(issues), 1)
        self.assertIn("sentence duplicates", issues[0])

    def test_different_inline_code_values_are_not_duplicates(self):
        folder = self._folder()
        first, second = folder / "FIRST.md", folder / "SECOND.md"
        first.write_text("# First\n\nThe configured command runs `first-value` in the launcher.\n", encoding="utf-8")
        second.write_text("# Second\n\nThe configured command runs `second-value` in the launcher.\n", encoding="utf-8")
        try:
            self.assertEqual(docs_duplicates.duplicate_sentence_issues([first, second]), [])
        finally:
            self._clean(first, second)

    def test_a_sentence_repeated_inside_one_file_is_left_alone(self):
        folder = self._folder()
        only, other = folder / "FIRST.md", folder / "SECOND.md"
        sentence = "The quick brown fox jumps over the lazy dog repeatedly.\n"
        only.write_text(f"# First\n\n{sentence}\n{sentence}", encoding="utf-8")
        other.write_text("# Second\n\nSomething entirely different lives here now.\n", encoding="utf-8")
        try:
            self.assertEqual(docs_duplicates.duplicate_sentence_issues([only, other]), [])
        finally:
            self._clean(only, other)

    def test_a_folder_without_a_hub_is_left_to_its_parent(self):
        folder = self._folder()
        first, second = folder / "FIRST.md", folder / "SECOND.md"
        first.write_text("# First\n", encoding="utf-8")
        second.write_text("# Second\n", encoding="utf-8")
        try:
            self.assertEqual(docs._hub_sibling_issues([first, second]), [])
        finally:
            self._clean(first, second)


class RunningListTests(unittest.TestCase):
    def test_a_regrouped_todo_loses_its_depth_and_its_empty_section_is_named(self):
        text = (
            "# TODO\n\n- intro\n\n## Measure engines and models\nDescription.\n\n- [ ] one ~1 h\n\n"
            "### Stray section\n\n- [ ] two ~1 h\n\n## Empty\nDescription only.\n\n## Next\n\n- [ ] three ~1 h\n"
        )
        issues = docs._running_list_issues("notes/TODO.md", text)
        self.assertTrue(any("Stray section: heading deeper than 2" in issue for issue in issues), issues)
        self.assertTrue(any("Empty: heading has no entries" in issue for issue in issues), issues)

    def test_a_repeated_heading_is_reported(self):
        text = "# TODO\n\n## Same\nDescription.\n\n- [ ] one ~1 h\n\n## Same\nDescription.\n\n- [ ] two ~1 h\n"
        issues = docs._running_list_issues("notes/TODO.md", text)
        self.assertTrue(any("Same: repeated heading" in issue for issue in issues), issues)

    def test_a_prose_section_in_another_running_list_stays_legal(self):
        text = "# Outcomes\n\n## Delivery\nTwo prose lines.\nMore prose, no list entries.\n"
        self.assertEqual(docs._running_list_issues("scripts/tests/notes/OUTCOMES.md", text), [])

    def test_an_unknown_todo_section_is_reported(self):
        text = "# TODO\n\n## Measure engines and models\nDescription.\n\n- [ ] one ~1 h\n\n## Waiting on a release\n- [ ] two\n"
        issues = docs._running_list_issues("notes/TODO.md", text)
        self.assertTrue(any("Waiting on a release: unknown TODO section" in issue for issue in issues), issues)

    def test_a_well_formed_todo_passes(self):
        text = "# TODO\n\n## Measure engines and models\nDescription.\n\n- [ ] one ~1 h\n\n## Work on my own code\nDescription.\n\n- [ ] two\n"
        self.assertEqual(docs._running_list_issues("notes/TODO.md", text), [])


class PathSpanTests(unittest.TestCase):
    def test_an_existing_repo_path_in_inline_code_passes(self):
        self.assertEqual(docs._path_span_issues("scripts/README.md", "See `scripts/config/models/catalog.json`."), [])

    def test_a_missing_repo_path_in_inline_code_is_reported(self):
        issues = docs._path_span_issues("scripts/README.md", "See `scripts/config/models/missing.json`.")
        self.assertEqual(len(issues), 1)
        self.assertIn("missing path", issues[0])

    def test_a_path_from_the_document_folder_is_resolved_there(self):
        self.assertEqual(docs._path_span_issues("scripts/review/README.md", "Run `checks/layout.py`."), [])
        issues = docs._path_span_issues("scripts/review/README.md", "Run `checks/missing.py`.")
        self.assertEqual(len(issues), 1)

    def test_a_placeholder_and_an_untracked_root_are_not_paths(self):
        text = "`scripts/tools/<group>.<module>` and `data/huggingface/models/x.gguf`."
        self.assertEqual(docs._path_span_issues("scripts/README.md", text), [])


class ListRunTests(unittest.TestCase):
    def test_a_run_over_the_limit_is_reported_once_at_its_start(self):
        text = "# T\n\n" + "".join(f"- item {i}\n" for i in range(7))
        issues = list_runs.issues("notes/fixture.md", text)
        self.assertEqual(len(issues), 1)
        self.assertIn("notes/fixture.md:3", issues[0])

    def test_no_file_keeps_a_baseline_over_the_limit(self):
        text = "".join(f"- item {i}\n" for i in range(15))
        self.assertEqual(len(list_runs.issues("scripts/download/frameworks/UPDATES.md", text)), 1)

    def test_fences_and_headings_break_runs_and_generated_pages_are_exempt(self):
        text = "- a\n- b\n- c\n\n```\n- not prose\n- also not prose\n```\n\n## Next\n\n- d\n- e\n- f\n"
        self.assertEqual(list_runs.issues("notes/fixture.md", text), [])
        generated = "".join(f"- item {i}\n" for i in range(9))
        self.assertEqual(list_runs.issues("notes/GENERATED-FIXTURE.md", generated), [])


class RootNavigationTests(unittest.TestCase):
    def test_an_area_hub_linking_onboarding_or_todo_is_reported(self):
        text = "# Scripts\n\n[onboarding](../notes/ONBOARDING.md)\n\n[todo](../notes/TODO.md)\n"
        issues = docs._root_navigation_issues("scripts/README.md", text)
        self.assertEqual(len(issues), 2)
        self.assertIn("root README owns it", issues[0])

    def test_root_readme_and_non_area_hubs_may_link_root_navigation(self):
        self.assertEqual(docs._root_navigation_issues("README.md", "[onboarding](notes/ONBOARDING.md)\n"), [])
        text = "[onboarding](../../notes/ONBOARDING.md)\n"
        self.assertEqual(docs._root_navigation_issues("scripts/foo/README.md", text), [])


class CatalogExampleTests(unittest.TestCase):
    def test_a_concrete_catalog_key_is_reported(self):
        from scripts.download.frameworks import framework_catalog

        key = framework_catalog.TOOLS[0].name
        issues = docs._catalog_example_issues("README.md", f"Run `{key}`.")
        self.assertEqual(len(issues), 1)
        self.assertIn("concrete catalog row", issues[0])

    def test_a_placeholder_is_not_a_catalog_key(self):
        self.assertEqual(docs._catalog_example_issues("README.md", "Run `<catalog-key>`."), [])

    def test_a_catalog_key_in_a_reference_table_first_column_is_not_an_example(self):
        from scripts.download.frameworks import framework_catalog

        key = framework_catalog.TOOLS[0].name
        table = f"| Entry | Run |\n| --- | --- |\n| `{key}` | command |\n"
        self.assertEqual(docs._catalog_example_issues("README.md", table), [])


if __name__ == "__main__":
    unittest.main()
