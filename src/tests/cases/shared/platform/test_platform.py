"""The platform package selects Windows 11 or Linux Ubuntu/Mint and covers their bindings."""

import ast
import unittest
from pathlib import Path

from src.config import project_config as project_cfg
from src.shared.platform import selection


class TargetSelectionTests(unittest.TestCase):
    def test_only_windows_and_linux_targets_are_accepted(self):
        self.assertEqual(selection.current_target(selection.WINDOWS_PLATFORM), "windows")
        self.assertEqual(selection.current_target(selection.LINUX_PLATFORM), "linux")
        with self.assertRaisesRegex(selection.UnsupportedPlatformError, "Unsupported host platform"):
            selection.current_target("darwin")

    def test_the_current_target_is_one_of_the_supported_targets(self):
        self.assertEqual(selection.current_target(), selection.TARGET)
        self.assertIn(selection.TARGET, selection.SUPPORTED_TARGETS)


def _public_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not node.name.startswith("_")
    }


class VocabularyTests(unittest.TestCase):
    def test_windows_and_linux_packages_expose_the_same_public_shape(self):
        root = project_cfg.SHARED_DIR / "platform"
        modules = sorted(path.name for path in (root / "windows").glob("*.py") if path.name != "__init__.py")
        self.assertEqual(
            modules, sorted(path.name for path in (root / "linux").glob("*.py") if path.name != "__init__.py")
        )
        for name in modules:
            with self.subTest(module=name):
                windows = _public_names(root / "windows" / name)
                linux = _public_names(root / "linux" / name)
                self.assertTrue(windows & linux, f"{name} shares no public names between targets")
                self.assertLessEqual(
                    windows - linux,
                    {"WindowsToolPaths", "tool_paths", "JobKernelHooks", "task_command", "create_args", "delete_args"},
                    name,
                )
                self.assertLessEqual(
                    linux - windows, {"PosixOps", "systemd_unit", "unit_path", "mount_data", "therock_selected"}, name
                )


if __name__ == "__main__":
    unittest.main()
