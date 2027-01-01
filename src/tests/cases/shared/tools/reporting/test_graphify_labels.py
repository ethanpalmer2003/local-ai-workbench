"""A community takes its name from the folder most of its nodes come from."""

import unittest

from src.tools import refresh_index


class NameForPathTests(unittest.TestCase):
    def test_a_launcher_component_is_named_after_its_engine(self):
        self.assertEqual(refresh_index.name_for_path("src/launchers/llamacpp/llamacpp.py"), "Launchers: llama.cpp")

    def test_the_cases_folder_does_not_become_part_of_the_name(self):
        self.assertEqual(refresh_index.name_for_path("src/tests/cases/llamacpp/x.py"), "Tests: llama.cpp")

    def test_a_role_without_a_component_keeps_the_role_name(self):
        self.assertEqual(refresh_index.name_for_path("src/review/checks/layout.py"), "Repository review: Checks")

    def test_a_file_directly_in_a_role_folder_names_that_plumbing(self):
        self.assertEqual(refresh_index.name_for_path("src/launchers/launch_util.py"), "Launcher plumbing")
        self.assertEqual(refresh_index.name_for_path("src/tests/run.py"), "Test runner")

    def test_a_shared_helper_folder_is_named_beyond_its_parent_role(self):
        self.assertEqual(refresh_index.name_for_path("src/benchmarks/shared/benchmark.py"), "Benchmark contract")
        self.assertEqual(refresh_index.name_for_path("src/tests/shared/paths.py"), "Test helpers")

    def test_two_levels_below_the_role_keep_sibling_engines_apart(self):
        self.assertEqual(
            refresh_index.name_for_path("src/launchers/asr/shared/streaming/live.py"), "Launchers: ASR Streaming"
        )

    def test_a_root_file_is_repository_root(self):
        self.assertEqual(refresh_index.name_for_path("pyproject.toml"), "Repository root")

    def test_a_path_outside_the_roles_keeps_its_top_folder(self):
        self.assertEqual(refresh_index.name_for_path("vendor/lib/thing.js"), "Repository: Vendor")


class CommunityNamesTests(unittest.TestCase):
    def nodes(self, *sources):
        return [{"community": 1, "source_file": source} for source in sources]

    def test_a_dominant_folder_names_the_whole_community(self):
        nodes = self.nodes("src/launchers/asr/a.py", "src/launchers/asr/b.py", "docs/TODO.md")
        self.assertEqual(refresh_index.community_names(nodes), {1: "Launchers: ASR"})

    def test_a_split_community_names_both_folders(self):
        nodes = self.nodes(
            "src/launchers/asr/a.py", "src/launchers/asr/b.py", "src/tests/cases/asr/c.py", "src/tests/cases/asr/d.py"
        )
        self.assertEqual(refresh_index.community_names(nodes), {1: "Launchers: ASR + Tests: ASR"})

    def test_a_small_second_share_stays_out_of_the_name(self):
        nodes = self.nodes("src/launchers/asr/a.py", "src/launchers/asr/b.py", "src/launchers/asr/c.py", "docs/TODO.md")
        self.assertEqual(refresh_index.community_names(nodes), {1: "Launchers: ASR"})
