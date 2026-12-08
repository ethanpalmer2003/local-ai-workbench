"""Model-to-engine support lookup: catalog, profiles, Strata configs and Loom cards."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.config.models.types import ModelDownload
from scripts.tests.shared.paths import CasePaths
from scripts.tools.reporting import model_support


class ModelSupportTests(unittest.TestCase):
    def test_a_catalog_entry_reports_whether_its_weights_are_installed(self):
        with CasePaths(__file__).temporary_directory() as folder:
            model = ModelDownload("llamacpp", "llamacpp/Qwen4-35B-A3B", None, str(Path(folder) / "qwen4.gguf"))
            rows = list(model_support.catalog_rows("qwen4", [model]))
            self.assertEqual(rows[0][1], "llamacpp/Qwen4-35B-A3B")
            self.assertEqual(rows[0][3], "no")

    def test_a_profile_resolves_its_model_label_through_the_catalog(self):
        with CasePaths(__file__).temporary_directory() as folder:
            weights = Path(folder) / "Inkling.gguf"
            weights.write_bytes(b"x")
            with patch.object(model_support.model_cfg, "path", return_value=weights):
                rows = list(model_support.profile_rows("inkling"))
            by_name = {row[1]: row for row in rows}
            self.assertEqual(by_name["inkling"][3], "yes")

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


class FitReportTests(unittest.TestCase):
    TENSORS = [
        ("token_embd.weight", 0),
        ("blk.0.attn_q.weight", 100_000_000),
        ("blk.0.ffn_gate_exps.weight", 200_000_000),
        ("blk.1.attn_q.weight", 1_200_000_000),
        ("blk.1.ffn_gate_exps.weight", 1_300_000_000),
        ("output.weight", 2_300_000_000),
    ]

    def test_experts_leave_the_gpu_by_block(self):
        report = model_support.fit_report(self.TENSORS, 2_400_000_000, 2.0, 0.0)
        self.assertEqual(report.blocks, 2)
        self.assertEqual([row.gpu_bytes for row in report.rows], [2_400_000_000, 1_400_000_000, 400_000_000])

    def test_the_budget_finds_the_first_fitting_split(self):
        report = model_support.fit_report(self.TENSORS, 2_400_000_000, 1.5, 0.0)
        first = next(row for row in report.rows if row.gpu_bytes <= report.budget_bytes)
        self.assertEqual(first.n_cpu_moe, 1)

    def test_a_ple_only_shard_is_refused(self):
        with self.assertRaises(ValueError):
            model_support.fit_report([("per_layer_token_embd.weight", 0)], 100, 16.0, 1.0)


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
