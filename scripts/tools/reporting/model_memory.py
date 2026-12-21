"""Estimate SSD, VRAM and RAM for dense, MoE and n-gram-table models from GGUF layout."""

import argparse
from pathlib import Path

from scripts.config.shared import contexts
from scripts.launchers.shared.services.vram_estimate import (
    TABLE_PLACEMENTS,
    inspect_model_layout,
    plan_model_memory,
    scale_model_layout,
)
from scripts.shared.tables import render_table

GB = 1_000_000_000
GIB = 1024**3


def _row(label: str, amount: int) -> list[str]:
    return [label, f"{amount / GB:.2f}", f"{amount / GIB:.2f}"]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--gguf", type=Path, required=True, help="main model GGUF. Reads metadata and tensor sizes only."
    )
    parser.add_argument("--table", type=Path, help="PLE or Engram side-table GGUF")
    parser.add_argument("--table-gb", type=float, help="side-table size in decimal GB when it is not installed")
    parser.add_argument("--main-gb", type=float, help="scale the reference layout to this main-shard decimal GB size")
    parser.add_argument("--context", type=int, default=contexts.REPO_WORK, help="context tokens for KV cache")
    parser.add_argument("--kv-bytes", type=float, default=1.0, help="KV bytes per element (1.0 = q8_0)")
    parser.add_argument("--n-cpu-moe", type=int, default=0, help="first N expert layers kept in host RAM")
    parser.add_argument("--table-placement", choices=TABLE_PLACEMENTS, default="ssd", help="where the side table lives")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.table is not None and args.table_gb is not None:
        parser.error("choose --table or --table-gb, not both")
    try:
        layout = inspect_model_layout(args.gguf)
        if args.main_gb is not None:
            layout = scale_model_layout(layout, round(args.main_gb * GB))
        if args.table is not None:
            if not args.table.is_file():
                raise FileNotFoundError(args.table)
            table_bytes = args.table.stat().st_size
        elif args.table_gb is not None:
            if args.table_gb < 0:
                parser.error("--table-gb cannot be negative")
            table_bytes = round(args.table_gb * GB)
        else:
            table_bytes = 0
        plan = plan_model_memory(
            layout,
            context=args.context,
            kv_bytes_per_elem=args.kv_bytes,
            n_cpu_moe=args.n_cpu_moe,
            table_bytes=table_bytes,
            table_placement=args.table_placement,
        )
    except (OSError, ValueError) as error:
        print(f"[FAIL] {error}")
        return 1
    print(f"[INFO] model: {layout.file_name} ({plan.kind}, {plan.blocks} blocks, {plan.n_cpu_moe} CPU expert layers)")
    print(f"[INFO] context: {plan.context}, table: {plan.table_placement}")
    rows = [
        _row("SSD total", plan.ssd_bytes),
        _row("VRAM total", plan.vram_bytes),
        _row("RAM total", plan.ram_bytes),
        _row("GPU weights", plan.weights_vram_bytes),
        _row("CPU experts", plan.cpu_expert_bytes),
        _row("KV cache", plan.kv_bytes),
        _row("GPU compute", plan.compute_bytes),
        _row("GPU runtime", plan.runtime_bytes),
        _row("Host overhead", plan.host_bytes),
    ]
    if plan.table_bytes:
        rows.append(_row(f"table ({plan.table_placement})", plan.table_bytes))
    print(render_table(rows, ("component", "GB", "GiB")))
    print(f"[INFO] active weights per token: {plan.active_weight_bytes / GB:.2f} GB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
