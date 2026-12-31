"""The review config derives one conventional tree and keeps state and log overrides separate."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.review.core.config import REVIEW, ReviewConfig
from scripts.shared.platform import api as platform_api
from scripts.tests.shared.model_free import fixture_processes


class ReviewConfigTests(unittest.TestCase):
    def test_a_custom_root_derives_the_repository_convention(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = ReviewConfig.for_root(root)
        self.assertEqual(config.source_root, root / "scripts")
        self.assertEqual(config.tests_root, root / "scripts" / "tests")
        self.assertEqual(config.review_root, root / "scripts" / "review")
        self.assertEqual(config.generated_checks_page, config.registries_root / "GENERATED-CHECKS.md")
        self.assertEqual(config.test_prefix, "scripts/tests/")
        self.assertEqual(config.typescript_config, root / "tsconfig.json")
        suffix = platform_api.EXECUTABLE_SUFFIX
        self.assertEqual(config.jscpd_tool, root / "frameworks" / "benchmarks" / "jscpd" / f"jscpd{suffix}")
        self.assertEqual(
            config.typescript_tool,
            root / "frameworks" / "benchmarks" / "typescript" / "node_modules" / "typescript" / "lib" / "tsc.js",
        )
        self.assertEqual(config.test_output_root, root / "runs" / "tests")
        self.assertEqual(config.benchmark_output_root, root / "data" / "benchmarks")

    def test_the_generic_profile_skips_ai_sections_and_keeps_text_checks(self):
        config = ReviewConfig.for_root(Path("root"))
        self.assertFalse(config.section_enabled("layout"))
        self.assertFalse(config.section_enabled("docs"))
        self.assertFalse(config.section_enabled("general specific"))
        self.assertFalse(config.section_enabled("model sync"))
        self.assertFalse(config.section_enabled("test coupling"))
        self.assertFalse(config.section_enabled("uncited numbers"))
        self.assertTrue(config.section_enabled("unslop"))
        self.assertTrue(config.section_enabled("technical writing"))
        self.assertTrue(config.section_enabled("line length"))

    def test_run_kinds_follow_the_configured_roots(self):
        config = ReviewConfig.for_root(Path("root"))
        self.assertEqual(config.kind_of(Path("tests/cases/probes/x.py")), "probes")
        self.assertEqual(config.kind_of(Path("tests/cases/shared/x.py")), "tests")
        self.assertEqual(config.kind_of(Path("benchmarks/x.py")), "benchmarks")
        self.assertEqual(config.kind_of(Path("launchers/x.py")), "other")

    def test_root_overrides_keep_generated_pages_and_logs_separate(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state = root / "var" / "state"
            generated = root / "var" / "generated"
            logs = root / "var" / "logs"
            config = ReviewConfig.for_root(root, state_root=state, generated_root=generated, logs_root=logs)
        self.assertEqual(config.state_root, state)
        self.assertEqual(config.generated_root, generated)
        self.assertEqual(config.jscpd_output_root, generated / "shared" / "jscpd")
        self.assertEqual(config.review_logs_root, logs / "shared" / "review")

    def test_layout_keeps_shared_data_paths_and_rebases_a_copy_root(self):
        from scripts.config import project_config
        from scripts.review.core import config as review_config

        shared = project_config.DATA_DIR / "benchmarks"
        self.assertEqual(review_config._layout(project_config.BASE_DIR, shared), shared)
        self.assertEqual(review_config._layout(Path("/copy"), shared), Path("/copy/data/benchmarks"))
        inside = project_config.BASE_DIR / "notes"
        self.assertEqual(review_config._layout(Path("/copy"), inside), Path("/copy/notes"))

    def test_the_generic_gate_import_does_not_load_component_checks(self):
        modules = (
            "scripts.review.checks.layout",
            "scripts.review.checks.docs",
            "scripts.review.checks.model_references",
            "scripts.review.checks.owned_tokens",
            "scripts.review.audit.import_floors",
            "scripts.review.audit.inventory_code",
            "scripts.review.audit.private_scan",
            "scripts.review.audit.general_specific_audit",
            "scripts.review.audit.uncited_numbers",
            "scripts.review.checks.message_durability",
            "scripts.review.tools.test_coupling",
            "scripts.review.registries.taxonomies",
        )
        code = (
            "import sys; from scripts.review import __main__; print([name for name in "
            + repr(modules)
            + " if name in sys.modules])"
        )
        env = {**os.environ, "PYTHONPATH": str(REVIEW.root), "REVIEW_GROUPS": "generic"}
        with fixture_processes():
            result = subprocess.run(
                [sys.executable, "-c", code], cwd=REVIEW.root, env=env, capture_output=True, text=True, check=False
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "[]")


if __name__ == "__main__":
    unittest.main()
