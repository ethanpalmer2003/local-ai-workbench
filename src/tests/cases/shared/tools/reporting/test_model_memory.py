"""Model memory planning covers dense, MoE and PLE/Engram table placements."""

import contextlib
import io
import struct
import unittest
from pathlib import Path

from src.launchers.shared.services import vram_estimate
from src.tests.shared.paths import CasePaths
from src.tools.reporting import model_memory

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

    def test_memory_plans_cover_dense_moe_tables_embeddings_and_scaling(self):
        with CasePaths(__file__).temporary_directory() as folder:
            dense_path = Path(folder) / "dense.gguf"
            _write_gguf(dense_path, _dense_metadata(), [("blk.0.attn_q.weight", 1000), ("output.weight", 500)])
            dense_total = dense_path.stat().st_size
            dense = vram_estimate.plan_model_memory(vram_estimate.inspect_model_layout(dense_path), context=1024)
            self.assertEqual(dense.kind, "dense")
            self.assertEqual(dense.weights_vram_bytes, dense_total)
            self.assertEqual(dense.cpu_expert_bytes, 0)
            self.assertEqual(dense.ssd_bytes, dense_total)
            self.assertEqual(dense.ram_bytes, round(vram_estimate.PLAN_HOST_MIB * MIB))
            self.assertEqual(dense.kv_bytes, round(0.25 * MIB * vram_estimate.Q8_0_BYTES_PER_ELEMENT))
            self.assertEqual(dense.min_weight_bytes, dense_total)
            self.assertEqual(dense.max_vram_bytes, dense.min_vram_bytes)

            moe_path = self._moe(folder)
            layout = vram_estimate.inspect_model_layout(moe_path)
            total = moe_path.stat().st_size
            moe = vram_estimate.plan_model_memory(layout, context=1024, n_cpu_moe=1)
            self.assertEqual(layout.expert_bytes_by_layer, {0: 1000, 1: 2000})
            self.assertEqual(layout.non_expert_bytes, total - 3000)
            self.assertEqual(moe.kind, "moe")
            self.assertEqual(moe.cpu_expert_bytes, 1000)
            self.assertEqual(moe.weights_vram_bytes, total - 1000)
            self.assertEqual(moe.ram_bytes, 1000 + round(vram_estimate.PLAN_HOST_MIB * MIB))
            self.assertEqual(moe.min_weight_bytes, total - 1000 - 2000 + round(2000 * 2 / 8))
            self.assertLess(moe.min_vram_bytes, moe.max_vram_bytes)
            with self.assertRaisesRegex(ValueError, "dense model"):
                vram_estimate.plan_model_memory(
                    vram_estimate.inspect_model_layout(dense_path), context=1024, n_cpu_moe=1
                )
            with self.assertRaisesRegex(ValueError, "exceeds"):
                vram_estimate.plan_model_memory(layout, context=1024, n_cpu_moe=layout.blocks + 1)

            baseline = vram_estimate.plan_model_memory(layout, context=1024, n_cpu_moe=1)
            ssd = vram_estimate.plan_model_memory(layout, context=1024, n_cpu_moe=1, table_bytes=4096)
            ram = vram_estimate.plan_model_memory(
                layout, context=1024, n_cpu_moe=1, table_bytes=4096, table_placement="ram"
            )
            vram = vram_estimate.plan_model_memory(
                layout, context=1024, n_cpu_moe=1, table_bytes=4096, table_placement="vram"
            )
            self.assertEqual(ssd.ssd_bytes, baseline.ssd_bytes + 4096)
            self.assertEqual(
                (ssd.max_vram_bytes, ssd.min_vram_bytes, ssd.ram_bytes),
                (baseline.max_vram_bytes, baseline.min_vram_bytes, baseline.ram_bytes),
            )
            self.assertEqual(
                (ram.ram_bytes, ram.max_vram_bytes, ram.min_vram_bytes),
                (baseline.ram_bytes + 4096, baseline.max_vram_bytes, baseline.min_vram_bytes),
            )
            self.assertEqual(
                (vram.max_vram_bytes, vram.min_vram_bytes, vram.ram_bytes),
                (baseline.max_vram_bytes + 4096, baseline.min_vram_bytes + 4096, baseline.ram_bytes),
            )

            doubled = vram_estimate.scale_model_layout(layout, layout.total_bytes * 2)
            self.assertEqual(doubled.total_bytes, layout.total_bytes * 2)
            self.assertEqual(doubled.expert_bytes_by_layer, {0: 2000, 1: 4000})
            self.assertEqual(
                doubled.non_expert_bytes + sum(doubled.expert_bytes_by_layer.values()), doubled.total_bytes
            )

            embed_path = Path(folder) / "embed.gguf"
            _write_gguf(
                embed_path,
                _moe_metadata(),
                [
                    ("token_embd.weight", 1500),
                    ("blk.0.ffn_gate_exps.weight", 1000),
                    ("blk.1.ffn_gate_exps.weight", 1000),
                    ("output.weight", 500),
                ],
            )
            embed_layout = vram_estimate.inspect_model_layout(embed_path)
            embed_total = embed_path.stat().st_size
            embed = vram_estimate.plan_model_memory(embed_layout, context=1024)
            self.assertEqual(embed_layout.token_embedding_bytes, 1500)
            self.assertEqual(embed.token_embedding_bytes, 1500)
            self.assertEqual(embed.weights_vram_bytes, embed_total - 1500)
            self.assertEqual(embed.ram_bytes, 1500 + round(vram_estimate.PLAN_HOST_MIB * MIB))
            self.assertEqual(embed.min_weight_bytes, embed_total - 1500 - 2000 + round(2000 * 2 / 8))
            self.assertTrue(embed.min_vram_bytes < embed.max_vram_bytes)
            small_embed = Path(folder) / "small.gguf"
            _write_gguf(small_embed, _moe_metadata(), [("token_embd.weight", 1500), ("blk.0.attn_q.weight", 1000)])
            small_total = small_embed.stat().st_size
            self.assertAlmostEqual(
                vram_estimate.gguf_estimate_mb(small_embed, compute_mib=0), (small_total - 1500) / MIB
            )
            self.assertAlmostEqual(
                vram_estimate.gguf_cpu_moe_estimate_mb(small_embed, 0, 0, compute_mib=0), (small_total - 1500) / MIB
            )

            one = vram_estimate.plan_model_memory(layout, context=1024, n_cpu_moe=1)
            zero = vram_estimate.plan_model_memory(layout, context=1024)
            fit = vram_estimate.fit_vram_plan(layout, context=1024, vram_bytes=one.max_vram_bytes)
            too_tight = vram_estimate.fit_vram_plan(layout, context=1024, vram_bytes=zero.max_vram_bytes - 1)
            assert fit is not None
            assert too_tight is not None
            self.assertEqual(fit.n_cpu_moe, 1)
            self.assertEqual(fit.max_vram_bytes, one.max_vram_bytes)
            self.assertEqual(too_tight.n_cpu_moe, 1)

    def test_attention_layouts_and_future_budget_cover_qwen4_and_glimmer(self):
        explicit = vram_estimate.AttentionLayout(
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
        self.assertEqual(vram_estimate.kv_cache_mib_for_layout(explicit, 131072), 1936.9375)
        fitting = vram_estimate.largest_fitting_quant(125, 0, 40_000_000_000)
        assert fitting is not None
        self.assertEqual(fitting[0], "IQ2_XS")
        qwen_saved = vram_estimate.AttentionLayout(
            full_layers=10,
            full_kv_heads=2,
            full_head_dim=256,
            indexer_layers=10,
            indexer_head_dim=256,
            recurrent_state_mib=68.13,
        )
        self.assertEqual(vram_estimate.kv_cache_mib_for_layout(qwen_saved, 131072), 1768.13)
        recurrent = [True] * 41
        ratios = [0] * 41
        for index in (3, 7, 11, 15, 19, 23, 27, 31, 35, 39, 40):
            recurrent[index] = False
            ratios[index] = 4
        qwen_meta = {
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
        qwen_layout = vram_estimate._attention_layout_from_metadata(qwen_meta)
        self.assertEqual(
            (qwen_layout.full_layers, qwen_layout.indexer_layers, qwen_layout.indexer_head_dim), (10, 10, 256)
        )
        self.assertAlmostEqual(qwen_layout.recurrent_state_mib, 68.1313, places=3)
        self.assertAlmostEqual(vram_estimate.kv_cache_mib_for_layout(qwen_layout, 131072), 1768.1313, places=3)
        self.assertAlmostEqual(
            vram_estimate._kv_cache_mib(qwen_meta, 131072, vram_estimate.Q8_0_BYTES_PER_ELEMENT), 1768.1313, places=3
        )
        glimmer_layout = vram_estimate._attention_layout_from_metadata(
            {
                "general.architecture": "muse-glimmer",
                "muse-glimmer.block_count": 52,
                "muse-glimmer.attention.head_count_kv": 2,
                "muse-glimmer.attention.key_length": 128,
                "muse-glimmer.attention.value_length": 128,
                "muse-glimmer.attention.sliding_window": 2048,
                "muse-glimmer.attention.sliding_window_pattern": [index % 4 != 3 for index in range(52)],
            }
        )
        self.assertEqual(
            (glimmer_layout.full_layers, glimmer_layout.sliding_layers, glimmer_layout.sliding_window), (13, 39, 2048)
        )
        self.assertAlmostEqual(vram_estimate.kv_cache_mib_for_layout(glimmer_layout, 131072), 925.4375, places=3)
        budget, rows = model_memory._future_rows(model_memory.FUTURE_MODELS, 131072)
        by_name = {row[0]: row for row in rows}
        self.assertAlmostEqual(budget / model_memory.GB, 41.93, places=1)
        self.assertEqual(by_name["Ling-3.3 Air"][-1], "Q2_K")
        self.assertEqual(by_name["Qwen4 Flash/Lite/Air"][-1], "IQ2_XS")
        self.assertEqual(by_name["NemoChonk Nano / Mistral 5 Nano"][-1], "IQ3_XXS")

    def test_cli_prints_plan_and_recommends_offload_split(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = self._moe(folder)
            layout = vram_estimate.inspect_model_layout(path)
            budget = vram_estimate.plan_model_memory(layout, context=1024, n_cpu_moe=1).max_vram_bytes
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
            for expected in (
                "moe, 2 blocks, 1 CPU expert layers",
                "SSD total",
                "VRAM max",
                "VRAM min",
                "Token embedding (RAM)",
                "RAM total",
                "table (ram)",
            ):
                self.assertIn(expected, text)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = model_memory.main(
                    ["--gguf", str(path), "--context", "1024", "--vram-gb", f"{budget / model_memory.GB + 1.0:.6f}"]
                )
            self.assertEqual(code, 0)
            text = out.getvalue()
            self.assertIn("first fit: --n-cpu-moe 1", text)
            self.assertIn("1.00 GB reserve", text)

    def test_the_generated_future_models_page_matches_the_yaml(self):
        self.assertEqual(
            model_memory.FUTURE_PAGE.read_text(encoding="utf-8"),
            model_memory._render_future_page(model_memory.FUTURE_MODELS),
        )


if __name__ == "__main__":
    unittest.main()
