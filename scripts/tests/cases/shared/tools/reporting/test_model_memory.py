"""Model memory planning covers dense, MoE and PLE/Engram table placements."""

import contextlib
import io
import struct
import unittest
from pathlib import Path

from scripts.launchers.shared.services import vram_estimate
from scripts.tests.shared.paths import CasePaths
from scripts.tools.reporting import model_memory

MIB = 1024 * 1024


def _text(value: str) -> bytes:
    raw = value.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def _write_gguf(path: Path, metadata: dict[str, object], tensors: list[tuple[str, int]]) -> None:
    def header(offsets: list[int]) -> bytes:
        parts = [b"GGUF", struct.pack("<IQQ", 3, len(tensors), len(metadata))]
        for key, value in metadata.items():
            parts.append(_text(key))
            if isinstance(value, str):
                parts.append(struct.pack("<I", 8) + _text(value))
            elif isinstance(value, int):
                parts.append(struct.pack("<II", 4, value))
            else:
                raise TypeError(type(value))
        for (name, _), offset in zip(tensors, offsets, strict=True):
            parts.append(_text(name) + struct.pack("<IQIQ", 1, 1, 0, offset))
        return b"".join(parts)

    placeholder = header([0] * len(tensors))
    offsets, cursor = [], len(placeholder)
    for _, size in tensors:
        offsets.append(cursor)
        cursor += size
    body = header(offsets)
    path.write_bytes(body + b"\0" * (cursor - len(body)))


def _moe_metadata() -> dict[str, object]:
    return {
        "general.architecture": "qwen4exp",
        "qwen4exp.block_count": 4,
        "qwen4exp.attention.head_count_kv": 2,
        "qwen4exp.attention.key_length": 16,
        "qwen4exp.attention.value_length": 16,
        "qwen4exp.full_attention_interval": 4,
        "qwen4exp.expert_count": 8,
        "qwen4exp.expert_used_count": 2,
    }


def _dense_metadata() -> dict[str, object]:
    return {
        "general.architecture": "llama",
        "llama.block_count": 4,
        "llama.attention.head_count_kv": 2,
        "llama.attention.key_length": 16,
        "llama.attention.value_length": 16,
    }


class ModelMemoryTests(unittest.TestCase):
    def _moe(self, folder: str) -> Path:
        path = Path(folder) / "moe.gguf"
        _write_gguf(
            path,
            _moe_metadata(),
            [
                ("blk.0.ffn_gate_exps.weight", 1000),
                ("blk.0.attn_q.weight", 100),
                ("blk.1.ffn_gate_exps.weight", 2000),
                ("output.weight", 300),
            ],
        )
        return path

    def test_dense_model_keeps_all_weights_in_vram_and_only_host_overhead_in_ram(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "dense.gguf"
            _write_gguf(path, _dense_metadata(), [("blk.0.attn_q.weight", 1000), ("output.weight", 500)])
            total = path.stat().st_size
            layout = vram_estimate.inspect_model_layout(path)
            plan = vram_estimate.plan_model_memory(layout, context=1024)
        self.assertEqual(plan.kind, "dense")
        self.assertEqual(plan.weights_vram_bytes, total)
        self.assertEqual(plan.cpu_expert_bytes, 0)
        self.assertEqual(plan.ssd_bytes, total)
        self.assertEqual(plan.ram_bytes, round(vram_estimate.PLAN_HOST_MIB * MIB))
        self.assertEqual(plan.kv_bytes, round(0.25 * MIB * vram_estimate.Q8_0_BYTES_PER_ELEMENT))
        self.assertEqual(plan.min_weight_bytes, total)
        self.assertEqual(plan.max_vram_bytes, plan.min_vram_bytes)

    def test_moe_model_moves_first_cpu_expert_layers_to_ram(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = self._moe(folder)
            layout = vram_estimate.inspect_model_layout(path)
            total = path.stat().st_size
            plan = vram_estimate.plan_model_memory(layout, context=1024, n_cpu_moe=1)
        self.assertEqual(layout.expert_bytes_by_layer, {0: 1000, 1: 2000})
        self.assertEqual(layout.non_expert_bytes, total - 3000)
        self.assertEqual(plan.kind, "moe")
        self.assertEqual(plan.cpu_expert_bytes, 1000)
        self.assertEqual(plan.weights_vram_bytes, total - 1000)
        self.assertEqual(plan.ram_bytes, 1000 + round(vram_estimate.PLAN_HOST_MIB * MIB))
        self.assertEqual(plan.min_weight_bytes, total - 1000 - 2000 + round(2000 * 2 / 8))
        self.assertLess(plan.min_vram_bytes, plan.max_vram_bytes)

    def test_moe_offload_rejects_dense_models_and_out_of_range_layers(self):
        with CasePaths(__file__).temporary_directory() as folder:
            moe = self._moe(folder)
            moe_layout = vram_estimate.inspect_model_layout(moe)
            dense_path = Path(folder) / "dense.gguf"
            _write_gguf(dense_path, _dense_metadata(), [("blk.0.attn_q.weight", 100)])
            dense_layout = vram_estimate.inspect_model_layout(dense_path)
        with self.assertRaisesRegex(ValueError, "dense model"):
            vram_estimate.plan_model_memory(dense_layout, context=1024, n_cpu_moe=1)
        with self.assertRaisesRegex(ValueError, "exceeds"):
            vram_estimate.plan_model_memory(moe_layout, context=1024, n_cpu_moe=moe_layout.blocks + 1)

    def test_table_placement_charges_one_pool_and_always_counts_ssd(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = self._moe(folder)
            layout = vram_estimate.inspect_model_layout(path)
        baseline = vram_estimate.plan_model_memory(layout, context=1024, n_cpu_moe=1)
        ssd = vram_estimate.plan_model_memory(layout, context=1024, n_cpu_moe=1, table_bytes=4096)
        ram = vram_estimate.plan_model_memory(
            layout, context=1024, n_cpu_moe=1, table_bytes=4096, table_placement="ram"
        )
        vram = vram_estimate.plan_model_memory(
            layout, context=1024, n_cpu_moe=1, table_bytes=4096, table_placement="vram"
        )
        self.assertEqual(ssd.ssd_bytes, baseline.ssd_bytes + 4096)
        self.assertEqual(ssd.max_vram_bytes, baseline.max_vram_bytes)
        self.assertEqual(ssd.min_vram_bytes, baseline.min_vram_bytes)
        self.assertEqual(ssd.ram_bytes, baseline.ram_bytes)
        self.assertEqual(ram.ram_bytes, baseline.ram_bytes + 4096)
        self.assertEqual(ram.max_vram_bytes, baseline.max_vram_bytes)
        self.assertEqual(ram.min_vram_bytes, baseline.min_vram_bytes)
        self.assertEqual(vram.max_vram_bytes, baseline.max_vram_bytes + 4096)
        self.assertEqual(vram.min_vram_bytes, baseline.min_vram_bytes + 4096)
        self.assertEqual(vram.ram_bytes, baseline.ram_bytes)

    def test_scaled_reference_layout_keeps_sizes_proportional(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = self._moe(folder)
            layout = vram_estimate.inspect_model_layout(path)
        doubled = vram_estimate.scale_model_layout(layout, layout.total_bytes * 2)
        self.assertEqual(doubled.total_bytes, layout.total_bytes * 2)
        self.assertEqual(doubled.expert_bytes_by_layer, {0: 2000, 1: 4000})
        self.assertEqual(doubled.non_expert_bytes + sum(doubled.expert_bytes_by_layer.values()), doubled.total_bytes)

    def test_token_embedding_moves_from_vram_to_host_ram(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "embed.gguf"
            _write_gguf(
                path,
                _moe_metadata(),
                [
                    ("token_embd.weight", 1500),
                    ("blk.0.ffn_gate_exps.weight", 1000),
                    ("blk.1.ffn_gate_exps.weight", 1000),
                    ("output.weight", 500),
                ],
            )
            layout = vram_estimate.inspect_model_layout(path)
            total = path.stat().st_size
            plan = vram_estimate.plan_model_memory(layout, context=1024)
        self.assertEqual(layout.token_embedding_bytes, 1500)
        self.assertEqual(plan.token_embedding_bytes, 1500)
        self.assertEqual(plan.weights_vram_bytes, total - 1500)
        self.assertEqual(plan.ram_bytes, 1500 + round(vram_estimate.PLAN_HOST_MIB * MIB))
        self.assertEqual(plan.min_weight_bytes, total - 1500 - 2000 + round(2000 * 2 / 8))
        self.assertTrue(plan.min_vram_bytes < plan.max_vram_bytes)
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "embed.gguf"
            _write_gguf(path, _moe_metadata(), [("token_embd.weight", 1500), ("blk.0.attn_q.weight", 1000)])
            total = path.stat().st_size
            self.assertAlmostEqual(vram_estimate.gguf_estimate_mb(path, compute_mib=0), (total - 1500) / MIB)
            self.assertAlmostEqual(
                vram_estimate.gguf_cpu_moe_estimate_mb(path, 0, 0, compute_mib=0), (total - 1500) / MIB
            )

    def test_budget_picks_the_first_n_cpu_moe_split_with_kv_included(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = self._moe(folder)
            layout = vram_estimate.inspect_model_layout(path)
            one = vram_estimate.plan_model_memory(layout, context=1024, n_cpu_moe=1)
            zero = vram_estimate.plan_model_memory(layout, context=1024)
            fit = vram_estimate.fit_vram_plan(layout, context=1024, vram_bytes=one.max_vram_bytes)
            too_tight = vram_estimate.fit_vram_plan(layout, context=1024, vram_bytes=zero.max_vram_bytes - 1)
        self.assertEqual(fit.n_cpu_moe, 1)
        self.assertEqual(fit.max_vram_bytes, one.max_vram_bytes)
        self.assertEqual(too_tight.n_cpu_moe, 1)

    def test_architecture_kv_cache_counts_full_sliding_and_mla_layers(self):
        layout = vram_estimate.AttentionLayout(
            full_layers=10,
            full_kv_heads=2,
            full_head_dim=256,
            sliding_layers=39,
            sliding_window=2048,
            sliding_kv_heads=2,
            sliding_head_dim=128,
            mla_layers=7,
            mla_kv_rank=512,
            mla_rope_len=64,
        )
        self.assertEqual(vram_estimate.kv_cache_mib_for_layout(layout, 131072), 1936.9375)
        self.assertEqual(vram_estimate.largest_fitting_quant(125, 0, 40_000_000_000)[0], "IQ2_XS")

    def test_qwen4_layout_matches_the_saved_128k_cache_breakdown(self):
        layout = vram_estimate.AttentionLayout(
            full_layers=10,
            full_kv_heads=2,
            full_head_dim=256,
            indexer_layers=10,
            indexer_head_dim=256,
            recurrent_state_mib=68.13,
        )
        self.assertEqual(vram_estimate.kv_cache_mib_for_layout(layout, 131072), 1768.13)

    def test_metadata_layout_adds_qwen4_indexer_and_recurrent_state(self):
        recurrent = [True] * 41
        ratios = [0] * 41
        for index in (3, 7, 11, 15, 19, 23, 27, 31, 35, 39, 40):
            recurrent[index] = False
            ratios[index] = 4
        metadata = {
            "general.architecture": "qwen4exp",
            "qwen4exp.block_count": 41,
            "qwen4exp.nextn_predict_layers": 1,
            "qwen4exp.attention.head_count_kv": 2,
            "qwen4exp.attention.key_length": 256,
            "qwen4exp.attention.value_length": 256,
            "qwen4exp.full_attention_interval": 4,
            "qwen4exp.attention.recurrent_layers": recurrent,
            "qwen4exp.attention.compress_ratios": ratios,
            "qwen4exp.attention.indexer.head_count": 4,
            "qwen4exp.attention.indexer.key_length": 128,
            "qwen4exp.ssm.conv_kernel": 4,
            "qwen4exp.ssm.inner_size": 4096,
            "qwen4exp.ssm.state_size": 128,
            "qwen4exp.ssm.group_count": 16,
            "qwen4exp.ssm.time_step_rank": 32,
            "qwen4exp.embedding_length": 2048,
            "qwen4exp.hyper_connection.count": 4,
            "qwen4exp.ple.layers": [1],
            "qwen4exp.ple.conv_kernel": 4,
            "qwen4exp.ple.ngram_size": 3,
        }
        layout = vram_estimate.attention_layout_from_metadata(metadata)
        self.assertEqual(layout.full_layers, 10)
        self.assertEqual(layout.indexer_layers, 10)
        self.assertEqual(layout.indexer_head_dim, 256)
        self.assertAlmostEqual(layout.recurrent_state_mib, 68.1313, places=3)
        self.assertAlmostEqual(vram_estimate.kv_cache_mib_for_layout(layout, 131072), 1768.1313, places=3)
        self.assertAlmostEqual(
            vram_estimate._kv_cache_mib(metadata, 131072, vram_estimate.Q8_0_BYTES_PER_ELEMENT), 1768.1313, places=3
        )

    def test_metadata_layout_honors_the_glimmer_sliding_pattern(self):
        pattern = [index % 4 != 3 for index in range(52)]
        metadata = {
            "general.architecture": "muse-glimmer",
            "muse-glimmer.block_count": 52,
            "muse-glimmer.attention.head_count_kv": 2,
            "muse-glimmer.attention.key_length": 128,
            "muse-glimmer.attention.value_length": 128,
            "muse-glimmer.attention.sliding_window": 2048,
            "muse-glimmer.attention.sliding_window_pattern": pattern,
        }
        layout = vram_estimate.attention_layout_from_metadata(metadata)
        self.assertEqual(layout.full_layers, 13)
        self.assertEqual(layout.sliding_layers, 39)
        self.assertEqual(layout.sliding_window, 2048)
        self.assertAlmostEqual(vram_estimate.kv_cache_mib_for_layout(layout, 131072), 925.4375, places=3)

    def test_future_table_uses_the_configured_resident_budget(self):
        budget, rows = model_memory._future_rows(model_memory.FUTURE_MODELS, 131072)
        by_name = {row[0]: row for row in rows}
        self.assertAlmostEqual(budget / model_memory.GB, 41.93, places=1)
        self.assertEqual(by_name["Ling-3.3 Air"][-1], "Q2_K")
        self.assertEqual(by_name["Qwen4 Flash/Lite/Air"][-1], "IQ2_XS")
        self.assertEqual(by_name["NemoChonk Nano / Mistral 5 Nano"][-1], "IQ3_XXS")

    def test_cli_prints_totals_and_table_placement(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = self._moe(folder)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = model_memory.main(
                    [
                        "--gguf",
                        str(path),
                        "--n-cpu-moe",
                        "1",
                        "--context",
                        "1024",
                        "--table-gb",
                        "0.001",
                        "--table-placement",
                        "ram",
                    ]
                )
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("moe, 2 blocks, 1 CPU expert layers", text)
        self.assertIn("SSD total", text)
        self.assertIn("VRAM max", text)
        self.assertIn("VRAM min", text)
        self.assertIn("Token embedding (RAM)", text)
        self.assertIn("RAM total", text)
        self.assertIn("table (ram)", text)

    def test_cli_vram_budget_reports_first_offload_split(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = self._moe(folder)
            layout = vram_estimate.inspect_model_layout(path)
            budget = vram_estimate.plan_model_memory(layout, context=1024, n_cpu_moe=1).max_vram_bytes
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = model_memory.main(
                    ["--gguf", str(path), "--context", "1024", "--vram-gb", f"{budget / model_memory.GB + 1.0:.6f}"]
                )
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("first fit: --n-cpu-moe 1", text)
        self.assertIn("1.00 GB reserve", text)


if __name__ == "__main__":
    unittest.main()
