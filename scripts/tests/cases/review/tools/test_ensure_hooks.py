"""A fresh clone installs every hook type on its first commit, not by hand."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.review.tools import ensure_hooks


class EnsureHooksTests(unittest.TestCase):
    def test_missing_hooks_lists_only_absent_types(self):
        self.assertEqual(ensure_hooks._missing_hooks(set(ensure_hooks.HOOK_TYPES)), [])
        self.assertEqual(ensure_hooks._missing_hooks(set()), list(ensure_hooks.HOOK_TYPES))

    def test_ensure_hooks_installs_missing_types_once(self):
        calls: list[str] = []

        def fake_install(hook_type: str) -> bool:
            calls.append(hook_type)
            return True

        with TemporaryDirectory() as folder:
            installed = ensure_hooks._ensure_hooks(Path(folder), install=fake_install)
            self.assertEqual(installed, list(ensure_hooks.HOOK_TYPES))
            self.assertEqual(calls, list(ensure_hooks.HOOK_TYPES))
            for hook_type in ensure_hooks.HOOK_TYPES:
                (Path(folder) / hook_type).touch()
            again = ensure_hooks._ensure_hooks(Path(folder), install=fake_install)
            self.assertEqual(again, [])
            self.assertEqual(calls, list(ensure_hooks.HOOK_TYPES))


if __name__ == "__main__":
    unittest.main()
