"""The mirror audit derives speech in one place and reports splits without moving anything."""

import unittest

from scripts.config import project_config as project_cfg
from scripts.review.audit import mirror_audit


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
            kinds <= {"partial group", "framework moved", "framework grouped", "unregistered folder", "speech split"}
        )


if __name__ == "__main__":
    unittest.main()
