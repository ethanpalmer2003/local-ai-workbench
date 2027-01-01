"""The taxonomy diff flags new shared members, index drift and unregistered vocabularies."""

import tempfile
import unittest
from pathlib import Path

from scripts.review.registries import taxonomies


def _registry() -> dict[str, taxonomies.Taxonomy]:
    return {
        "Alpha": taxonomies.Taxonomy("Alpha", "label", "owner-a", frozenset({"x", "shared"})),
        "Beta": taxonomies.Taxonomy("Beta", "label", "owner-b", frozenset({"y", "shared"})),
        "Gamma": taxonomies.Taxonomy("Gamma", "entry", "owner-c", frozenset({"z"})),
    }


class TaxonomyDiffTests(unittest.TestCase):
    def test_discovery_finds_slug_collections_and_string_enums(self):
        source = (
            "from enum import Enum\n"
            "MODES = ('a', 'b')\n"
            "_CATEGORIES = ('a', 'b')\n"
            "IGNORED = ('a', 'b')\n"
            "TARGET_PATHS = ('a/b', 'c')\n"
            "class State(str, Enum):\n"
            "    ONE = 'one'\n"
            "    TWO = 'two'\n"
            "class Single(str, Enum):\n"
            "    ONE = 'one'\n"
        )
        found = taxonomies._source_vocabularies("owner.py", source)
        self.assertEqual(
            [(item.name, item.members) for item in found],
            [("MODES", frozenset({"a", "b"})), ("State", frozenset({"one", "two"}))],
        )

    def test_unregistered_vocabulary_reports_without_a_covering_owner_taxonomy(self):
        vocabularies = [taxonomies.Vocabulary("owner.py", 3, "CATEGORIES", frozenset({"a", "b"}))]
        self.assertEqual(taxonomies._unregistered({}, vocabularies, {}), vocabularies)
        registry = {"Existing": taxonomies.Taxonomy("Existing", "label", "owner.py", frozenset({"a", "b", "c"}))}
        self.assertEqual(taxonomies._unregistered(registry, vocabularies, {}), [])
        other_owner = {"Existing": taxonomies.Taxonomy("Existing", "label", "other.py", frozenset({"a", "b", "c"}))}
        self.assertEqual(taxonomies._unregistered(other_owner, vocabularies, {}), vocabularies)
        split = {
            "First": taxonomies.Taxonomy("First", "selection", "owner.py", frozenset({"a"})),
            "Second": taxonomies.Taxonomy("Second", "selection", "owner.py", frozenset({"b"})),
        }
        self.assertEqual(taxonomies._unregistered(split, vocabularies, {}), vocabularies)
        exceptions = {("owner.py", "CATEGORIES"): "a named non-label exception"}
        self.assertEqual(taxonomies._unregistered({}, vocabularies, exceptions), [])

    def test_overlap_names_both_sides_and_the_members(self):
        self.assertEqual(taxonomies._overlapping(_registry()), [("Alpha", "Beta", frozenset({"shared"}))])

    def test_disjoint_taxonomies_report_nothing(self):
        registry = _registry()
        registry["Beta"] = taxonomies.Taxonomy("Beta", "label", "owner-b", frozenset({"y"}))
        self.assertEqual(taxonomies._overlapping(registry), [])

    def test_drift_fires_in_either_direction(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "index.md"
            path.write_text("| Family | Applies to |\n| --- | --- |\n| Alpha | things |\n", encoding="utf-8")
            self.assertEqual(taxonomies._index_drift(_registry(), path), {"Beta"})
            path.write_text(
                "| Family | Applies to |\n| --- | --- |\n| Alpha | things |\n| Extra | things |\n", encoding="utf-8"
            )
            self.assertEqual(taxonomies._index_drift(_registry(), path), {"Beta", "Extra"})

    def test_label_and_selection_values_use_hyphens_not_underscores(self):
        self.assertEqual(taxonomies._separator_issues(_registry()), [])
        mixed = {"Mixed": taxonomies.Taxonomy("Mixed", "label", "owner.py", frozenset({"bad_value"}))}
        self.assertEqual(taxonomies._separator_issues(mixed), ["Mixed uses an underscore in label 'bad_value'"])

    def test_live_registry_matches_the_index_and_holds_only_known_overlaps(self):
        known = taxonomies.build_taxonomies()
        self.assertEqual(taxonomies._separator_issues(known), [])
        self.assertEqual(taxonomies._index_drift(known), set())
        names = sorted(known)
        raw = set()
        for index, left in enumerate(names):
            for right in names[index + 1 :]:
                if known[left].members & known[right].members:
                    raw.add(frozenset((left, right)))
        self.assertEqual(raw, set(taxonomies.KNOWN_OVERLAPS))

    def test_every_discovered_vocabulary_is_registered_or_named_non_label(self):
        self.assertEqual(taxonomies._unregistered(taxonomies.build_taxonomies()), [])


if __name__ == "__main__":
    unittest.main()
