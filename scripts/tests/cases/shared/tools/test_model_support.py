"""Model-to-engine support lookup: catalog, profiles, Strata configs and Loom cards."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.config.models.types import ModelDownload
from scripts.launchers.llamacpp.llamacpp_profiles import LLMProfile
from scripts.tests.shared.paths import CasePaths
from scripts.tools.reporting import model_support


class ModelSupportTests(unittest.TestCase):
    def test_a_catalog_entry_reports_whether_its_weights_are_installed(self):
        with CasePaths(__file__).temporary_directory() as folder:
            model = ModelDownload("llamacpp", "llamacpp/Qwen4-35B-A3B", None, str(Path(folder) / "qwen4.gguf"))
            rows = list(model_support.catalog_rows("qwen4", [model]))
            self.assertEqual(rows[0][1], "llamacpp/Qwen4-35B-A3B")
            self.assertEqual(rows[0][3], "no")

    def test_a_profile_resolves_its_model_name_through_the_catalog(self):
        with CasePaths(__file__).temporary_directory() as folder:
            weights = Path(folder) / "Inkling.gguf"
            weights.write_bytes(b"x")
            name = model_support.ALL_LLAMACPP_PROFILES["inkling"].model
            rows = list(model_support.profile_rows("inkling", {name: weights}))
            by_name = {row[1]: row for row in rows}
            self.assertEqual(by_name["inkling"][3], "yes")

    def test_an_absolute_profile_path_is_checked_directly(self):
        with CasePaths(__file__).temporary_directory() as folder:
            weights = Path(folder) / "Qwen4.Q4.gguf"
            weights.write_bytes(b"x")
            fake = {"qwen4": LLMProfile(model=str(weights), ini="qwen4.ini")}
            with patch.object(model_support, "ALL_LLAMACPP_PROFILES", fake):
                rows = list(model_support.profile_rows("qwen4"))
        self.assertEqual(rows, [("llama.cpp profile", "qwen4", str(weights), "yes")])

    def test_a_strata_config_names_its_model_and_reports_a_missing_path(self):
        with CasePaths(__file__).temporary_directory() as folder:
            config = Path(folder) / "qwen4.json"
            config.write_text(
                json.dumps({"model_name": "qwen4-a3b", "args": ["--native", r"C:\missing\qwen4.gguf"]}),
                encoding="utf-8",
            )
            rows = list(model_support.strata_rows("qwen4", [config]))
            self.assertEqual(rows[0][1], "qwen4")
            self.assertEqual(rows[0][3], "config")

    def test_a_loom_card_matches_on_its_model_id(self):
        with CasePaths(__file__).temporary_directory() as folder:
            card = Path(folder) / "qwen4" / "model.json"
            card.parent.mkdir()
            card.write_text(json.dumps({"model": {"id": "Qwen/Qwen4-35B-A3B"}}), encoding="utf-8")
            rows = list(model_support.loom_rows("qwen4", Path(folder)))
            self.assertEqual(rows[0][2], "Qwen/Qwen4-35B-A3B")


def _u32(value: int) -> bytes:
    return value.to_bytes(4, "little")


def _u64(value: int) -> bytes:
    return value.to_bytes(8, "little")


def _text(value: str) -> bytes:
    raw = value.encode("utf-8")
    return _u64(len(raw)) + raw


class GgufHeaderTests(unittest.TestCase):
    def test_the_architecture_is_read_from_a_minimal_header(self):
        header = b"GGUF" + _u32(3) + _u64(0) + _u64(1)
        header += _text("general.architecture") + _u32(8) + _text("qwen4exp")
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "qwen4.gguf"
            path.write_bytes(header)
            self.assertEqual(model_support.gguf_architecture(path), "qwen4exp")

    def test_architecture_names_come_from_the_llm_arch_names_table(self):
        source = 'static const char * LLM_ARCH_NAMES[] = {\n { LLM_ARCH_QWEN4EXP, "qwen4exp" },\n { LLM_ARCH_LLAMA, "llama" },\n};'
        self.assertEqual(model_support.supported_architectures(source), ["qwen4exp", "llama"])


if __name__ == "__main__":
    unittest.main()
