"""The mirror audit derives speech in one place and reports splits without moving anything."""

import unittest

from scripts.config import project_config as project_cfg
from scripts.review.audit import mirror_audit
from scripts.review.registries import taxonomies


class MirrorAuditTests(unittest.TestCase):
    def test_speech_row_unions_asr_and_audiocpp(self):
        rows = {row.component: row for row in mirror_audit._rows(project_cfg.COMPONENTS, project_cfg.BASE_DIR)}
        self.assertIn("speech", rows)
        self.assertEqual(set(rows["speech"].present) | set(rows["speech"].missing), set(mirror_audit.PURPOSE_ROOTS))

    def test_findings_name_framework_grouping(self):
        rows = mirror_audit._rows(project_cfg.COMPONENTS, project_cfg.BASE_DIR)
        findings = mirror_audit._findings(rows, project_cfg.COMPONENTS, project_cfg.BASE_DIR)
        kinds = {item.kind for item in findings}
        self.assertTrue(
            kinds
            <= {
                "missing mirror",
                "undeclared mirror",
                "framework moved",
                "framework grouped",
                "unregistered folder",
                "speech split",
            }
        )

    def test_benchmark_split_without_audiocpp_runners_is_allowed(self):
        rows = mirror_audit._rows(project_cfg.COMPONENTS, project_cfg.BASE_DIR)
        findings = mirror_audit._findings(rows, project_cfg.COMPONENTS, project_cfg.BASE_DIR)
        self.assertFalse([item for item in findings if item.detail.startswith("speech members split in benchmarks")])

    def test_test_purpose_folders_are_exempt(self):
        rows = mirror_audit._rows(project_cfg.COMPONENTS, project_cfg.BASE_DIR)
        findings = mirror_audit._findings(rows, project_cfg.COMPONENTS, project_cfg.BASE_DIR)
        flagged = {path for item in findings for path in item.paths}
        for name in mirror_audit.TEST_PURPOSE_FOLDERS:
            self.assertNotIn(f"scripts/tests/cases/{name}", flagged)

    def test_every_taxonomy_owner_exists(self):
        self.assertEqual(taxonomies._stale_owners(taxonomies._build_taxonomies()), [])

    def test_a_missing_models_mirror_is_not_a_finding(self):
        from pathlib import Path

        rows = {"avalon": mirror_audit.MirrorRow("avalon", ("frameworks",), ("models",))}
        components = {"avalon": project_cfg.ComponentPaths("avalon", mirrors=("frameworks", "models"))}
        findings = mirror_audit._declared_findings(rows, components, Path("."))
        self.assertEqual(findings, [])

    def test_shared_framework_override_is_allowed(self):
        findings = mirror_audit._framework_findings(project_cfg.COMPONENTS, project_cfg.BASE_DIR)
        self.assertFalse([item for item in findings if "speech/asr/llamacpp" in item.detail])

    def test_leaves_are_not_declared_mirror_checked(self):
        rows = mirror_audit._rows(project_cfg.COMPONENTS, project_cfg.BASE_DIR)
        findings = mirror_audit._declared_findings(
            {row.component: row for row in rows}, project_cfg.COMPONENTS, project_cfg.BASE_DIR
        )
        flagged = {item.detail.split()[0] for item in findings}
        self.assertTrue(all("/" not in name for name in flagged))


if __name__ == "__main__":
    unittest.main()
