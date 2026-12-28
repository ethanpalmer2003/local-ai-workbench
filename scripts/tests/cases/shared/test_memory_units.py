import os
import unittest
from unittest import mock

from scripts.config.shared import memory_units
from scripts.shared.io import sizes


class MemoryUnitTests(unittest.TestCase):
    def setUp(self):
        self.store: dict[str, str] = {}

        def getter(key: str, fallback: str = "") -> str:
            return self.store.get(key, fallback)

        def setter(key: str, value: str) -> None:
            self.store[key] = value

        self.addCleanup(mock.patch.stopall)
        mock.patch("scripts.config.local_overlay.ui_setting", side_effect=getter).start()
        mock.patch("scripts.config.local_overlay.set_ui_setting", side_effect=setter).start()
        mock.patch.dict(os.environ, {"MEMORY_UNIT": ""}).start()

    def tearDown(self):
        memory_units.set_memory_unit("GiB")

    def test_default_is_binary_gib_and_shared_size_uses_it(self):
        self.assertEqual(memory_units.memory_unit(), memory_units.MemoryUnit.GIB)
        self.assertEqual(memory_units.format_memory(3 * 1024**3, decimals=1), "3.0 GiB")
        self.assertEqual(sizes.human_size(3 * 1024**3), "3.0 GiB")

    def test_environment_switches_to_decimal_gb_everywhere(self):
        with mock.patch.dict(os.environ, {"MEMORY_UNIT": "GB"}):
            self.assertEqual(memory_units.memory_unit(), memory_units.MemoryUnit.GB)
            self.assertEqual(memory_units.format_memory(3_000_000_000, decimals=2), "3.00 GB")
            self.assertEqual(sizes.human_size(3_000_000_000), "3.0 GB")
            self.assertEqual(sizes.human_size(3 * 1024**3), "3.2 GB")

    def test_persisted_choice_wins_over_default_and_applies_immediately(self):
        self.assertEqual(memory_units.set_memory_unit("GB"), "GB")
        self.assertEqual(memory_units.memory_unit(), memory_units.MemoryUnit.GB)
        self.assertEqual(sizes.human_size(2_000_000), "2.0 MB")
        self.assertEqual(memory_units.set_memory_unit("GiB"), "GiB")
        self.assertEqual(memory_units.format_memory(2 * 1024**2, decimals=0), "0 GiB")

    def test_malformed_environment_value_falls_back_to_gib(self):
        with mock.patch.dict(os.environ, {"MEMORY_UNIT": "TB"}):
            self.assertEqual(memory_units.memory_unit(), memory_units.MemoryUnit.GIB)

    def test_constant_byte_count_keeps_its_unit(self):
        self.assertEqual(memory_units.human_size(512, unit=memory_units.MemoryUnit.GB), "512 B")
        self.assertEqual(memory_units.human_size(0), "-")
