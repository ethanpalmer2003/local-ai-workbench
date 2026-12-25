"""Version pins: exact pins require a live reason row and stale rows fail."""

import unittest
from pathlib import Path

from scripts.review.checks import version_pins
from scripts.tests.shared.model_free import fixture_processes
from scripts.tests.shared.paths import CasePaths


class VersionPinTests(unittest.TestCase):
    def test_exact_python_requirements_are_pins_and_ranges_are_not(self):
        self.assertEqual(version_pins._requirement_pin("requests==2.32.3"), "requests==2.32.3")
        self.assertEqual(
            version_pins._requirement_pin("graphifyy[mcp,openai] == 0.9.112"), "graphifyy[mcp,openai]==0.9.112"
        )
        self.assertIsNone(version_pins._requirement_pin("requests>=2.32.3"))
        self.assertIsNone(version_pins._requirement_pin("requests"))

    def test_npm_and_plugin_pins_are_detected(self):
        self.assertEqual(version_pins._npm_pin("left-pad", "1.3.0"), "left-pad@1.3.0")
        self.assertIsNone(version_pins._npm_pin("left-pad", "^1.3.0"))
        self.assertIsNone(version_pins._npm_pin("owner/repo", "github:owner/repo#main"))
        self.assertEqual(
            version_pins._plugin_pin("github:atvari-eu/opencode-decisions@37de07c"),
            "github:atvari-eu/opencode-decisions@37de07c",
        )
        self.assertEqual(version_pins._plugin_pin("@scope/plugin@1.2.3"), "@scope/plugin@1.2.3")
        self.assertIsNone(version_pins._plugin_pin("github:atvari-eu/opencode-decisions"))

    def test_manifest_and_receipt_detectors_find_exact_pins(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            pyproject = root / "pyproject.toml"
            pyproject.write_text('[project]\ndependencies = ["requests==2.32.3", "rich>=13"]\n', encoding="utf-8")
            manifest = root / "package.json"
            manifest.write_text('{"dependencies": {"left-pad": "1.3.0", "other": "^2.0.0"}}\n', encoding="utf-8")
            receipt = root / "tools" / "graphifyy" / "uv-receipt.toml"
            receipt.parent.mkdir(parents=True)
            receipt.write_text(
                '[tool]\nrequirements = [{ name = "graphifyy", extras = ["mcp"], specifier = "==0.9.112" }]\n',
                encoding="utf-8",
            )
            corpus = root / "corpus.json"
            corpus.write_text(
                '{"corpus": "google/fleurs", "revision": "70bb2e84b976b7e960aa89f1c648e09c59f894dd"}\n',
                encoding="utf-8",
            )
            self.assertEqual(
                version_pins._pyproject_pins(pyproject, "pyproject.toml"),
                [version_pins.Pin("pyproject.toml", "requests==2.32.3")],
            )
            self.assertEqual(
                version_pins._package_json_pins(manifest, "package.json"),
                [version_pins.Pin("package.json", "left-pad@1.3.0")],
            )
            self.assertEqual(
                version_pins._uv_receipt_pins(root / "tools"),
                [version_pins.Pin("uv-tool:graphifyy", "graphifyy[mcp]==0.9.112")],
            )
            self.assertEqual(
                version_pins._revision_pins(corpus, "corpus.json"),
                [version_pins.Pin("corpus.json", "google/fleurs@70bb2e84b976b7e960aa89f1c648e09c59f894dd")],
            )

    def test_documented_entries_require_a_reason_and_a_live_pin(self):
        pin = version_pins.Pin("pyproject.toml", "requests==2.32.3")
        reason = version_pins.PinEntry("pyproject.toml", "requests==2.32.3", "Server compatibility holds here.")
        self.assertEqual(version_pins._pin_issues([pin], [reason]), [])
        missing = version_pins._pin_issues([pin], [])
        self.assertTrue(any("has no reason" in issue for issue in missing), missing)
        empty = version_pins._pin_issues([pin], [version_pins.PinEntry(reason.where, reason.pin, " ")])
        self.assertTrue(any("empty reason" in issue for issue in empty), empty)
        stale = version_pins._pin_issues([], [reason])
        self.assertTrue(any("matches no current pin" in issue for issue in stale), stale)
        duplicate = version_pins._pin_issues([pin], [reason, reason])
        self.assertTrue(any("duplicate reason rows" in issue for issue in duplicate), duplicate)

    def test_the_document_parser_reads_reason_rows(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "PINS.md"
            path.write_text(
                "| Pin | Where | Reason |\n| --- | --- | --- |\n"
                "| `requests==2.32.3` | `pyproject.toml` | Server compatibility holds here. |\n",
                encoding="utf-8",
            )
            self.assertEqual(
                version_pins.documented_pins(path),
                [version_pins.PinEntry("pyproject.toml", "requests==2.32.3", "Server compatibility holds here.")],
            )

    @fixture_processes()
    def test_the_repository_pins_have_documented_reasons(self):
        self.assertEqual(version_pins._scan(), [])


if __name__ == "__main__":
    unittest.main()
