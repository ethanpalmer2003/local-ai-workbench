"""Estimate SSD, VRAM and RAM for GGUF layouts and uninstalled model specs."""

import argparse
from pathlib import Path

import yaml

from src.config import project_config as project_cfg
from src.config.shared import contexts, memory_units
from src.launchers.shared.services.vram_estimate import (
    MIB,
    PLAN_COMPUTE_MIB,
    PLAN_HOST_MIB,
    PLAN_RUNTIME_MIB,
    TABLE_PLACEMENTS,
    AttentionLayout,
    MemoryPlan,
    ModelLayout,
    fit_vram_plan,
    inspect_model_layout,
    kv_cache_mib_for_layout,
    largest_fitting_quant,
    plan_model_memory,
    scale_model_layout,
)
from src.shared.io.generated_page import metadata_lines, publish
from src.shared.tables import render_table

GB = 1_000_000_000
FUTURE_MODELS = project_cfg.FUTURE_MODELS_PATH
FUTURE_PAGE = project_cfg.GENERATED_FUTURE_MODELS_PAGE


def _row(label: str, amount: int) -> list[str]:
    return [label, f"{amount / memory_units.memory_unit().divider:.2f}"]


def _future_budget(payload: dict[str, object]) -> float:
    budget = payload.get("budget")
    if not isinstance(budget, dict):
        raise ValueError("future_models.yaml needs a budget object")
    usable = (
        float(budget.get("ram_gb", 0))
        + float(budget.get("vram_gb", 0))
        - float(budget.get("ram_reserve_gb", 0))
        - float(budget.get("vram_reserve_gb", 0))
    ) * GB
    runtime = (PLAN_COMPUTE_MIB + PLAN_RUNTIME_MIB + PLAN_HOST_MIB) * MIB
    return usable - runtime


def _future_rows(path: Path, context: int) -> tuple[float, list[list[str]]]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path}: expected a YAML mapping")
    models = payload.get("models")
    if not isinstance(models, list):
        raise ValueError(f"{path}: needs a models list")
    budget = _future_budget(payload)
    rows = []
    for raw in models:
        if not isinstance(raw, dict) or not isinstance(raw.get("attention"), dict):
            raise ValueError(f"{path}: each model needs attention fields")
        main = float(raw["main_params_b"])
        active = float(raw["active_params_b"])
        ngram = float(raw.get("ngram_params_b", 0.0))
        layout = AttentionLayout(**raw["attention"])
        kv_bytes = kv_cache_mib_for_layout(layout, context) * MIB
        quant = largest_fitting_quant(main, kv_bytes, budget)
        rows.append(
            [
                str(raw["expected"]),
                str(raw["reference"]),
                f"{main:g}B",
                f"{active:g}B",
                f"{main - active:g}B",
                f"{ngram:g}B",
                memory_units.format_memory(kv_bytes, decimals=2),
                quant[0] if quant else "none",
            ]
        )
    return budget, rows


def _print_future(path: Path, context: int) -> None:
    budget, rows = _future_rows(path, context)
    print(f"[INFO] resident budget for weights and KV: {memory_units.format_memory(budget, decimals=2)}")
    print(render_table(rows, ("expected", "reference", "main", "active", "non-active", "ngram", "KV 128K Q8", "quant")))


def _render_future_page(path: Path = FUTURE_MODELS) -> str:
    raw = path.read_text(encoding="utf-8")
    payload = yaml.safe_load(raw)
    if not isinstance(payload, dict):
        raise ValueError(f"{path}: expected a YAML mapping")
    return "\n".join(
        [
            "# Future models YAML",
            "",
            *metadata_lines(
                "src.tools.reporting.model_memory --write-future-page",
                "Show the future model parameter and watch YAML verbatim.",
                f"`{project_cfg.repo_relative(path)}`.",
            ),
            "",
            "```yaml",
            raw.rstrip("\n"),
            "```",
            "",
        ]
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--gguf", type=Path, help="main model GGUF. Reads metadata and tensor sizes only.")
    source.add_argument("--future", action="store_true", help=f"print the future model table from {FUTURE_MODELS}")
    source.add_argument(
        "--write-future-page", action="store_true", help=f"write the generated YAML page at {FUTURE_PAGE}"
    )
    parser.add_argument("--check", action="store_true", help="with --write-future-page, report a stale page")
    parser.add_argument("--table", type=Path, help="PLE or Engram side-table GGUF")
    parser.add_argument("--table-gb", type=float, help="side-table size in decimal GB when it is not installed")
    parser.add_argument("--main-gb", type=float, help="scale the reference layout to this main-shard decimal GB size")
    parser.add_argument("--context", type=int, default=contexts.REPO_WORK, help="context tokens for KV cache")
    parser.add_argument("--kv-bytes", type=float, default=34 / 32, help="KV bytes per element (1.0625 = q8_0)")
    parser.add_argument("--n-cpu-moe", type=int, help="first N expert layers kept in host RAM")
    parser.add_argument("--vram-gb", type=float, help="total VRAM in decimal GB. picks the first fitting n-cpu-moe")
    parser.add_argument(
        "--vram-reserve-gb", type=float, default=1.0, help="VRAM reserved for OS with --vram-gb (default 1)"
    )
    parser.add_argument("--table-placement", choices=TABLE_PLACEMENTS, default="ssd", help="where the side table lives")
    return parser


def _side_table_bytes(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    if args.table is not None:
        if not args.table.is_file():
            raise FileNotFoundError(args.table)
        return args.table.stat().st_size
    if args.table_gb is not None:
        if args.table_gb < 0:
            parser.error("--table-gb cannot be negative")
        return round(args.table_gb * GB)
    return 0


def _plan_for_args(
    parser: argparse.ArgumentParser, args: argparse.Namespace, layout: ModelLayout, table_bytes: int
) -> MemoryPlan:
    if args.vram_gb is None:
        return plan_model_memory(
            layout,
            context=args.context,
            kv_bytes_per_elem=args.kv_bytes,
            n_cpu_moe=args.n_cpu_moe or 0,
            table_bytes=table_bytes,
            table_placement=args.table_placement,
        )
    if args.vram_gb <= 0 or args.vram_reserve_gb < 0:
        parser.error("--vram-gb must be positive and --vram-reserve-gb cannot be negative")
    if args.n_cpu_moe is not None:
        parser.error("choose --n-cpu-moe or --vram-gb, not both")
    budget = round((args.vram_gb - args.vram_reserve_gb) * GB)
    print(f"[INFO] VRAM budget: {args.vram_gb:.2f} GB - {args.vram_reserve_gb:.2f} GB reserve = {budget / GB:.2f} GB")
    plan = fit_vram_plan(
        layout,
        context=args.context,
        vram_bytes=budget,
        kv_bytes_per_elem=args.kv_bytes,
        table_bytes=table_bytes,
        table_placement=args.table_placement,
    )
    if plan is None:
        if not layout.is_moe:
            raise ValueError(f"dense model does not fit {budget / GB:.2f} GB after reserve")
        raise ValueError(f"no n-cpu-moe split fits {budget / GB:.2f} GB after reserve")
    print(f"[INFO] first fit: --n-cpu-moe {plan.n_cpu_moe}")
    return plan


def _run_gguf(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    try:
        layout = inspect_model_layout(args.gguf)
        if args.main_gb is not None:
            layout = scale_model_layout(layout, round(args.main_gb * GB))
        plan = _plan_for_args(parser, args, layout, _side_table_bytes(parser, args))
    except (OSError, ValueError) as error:
        print(f"[FAIL] {error}")
        return 1
    print(f"[INFO] model: {layout.file_name} ({plan.kind}, {plan.blocks} blocks, {plan.n_cpu_moe} CPU expert layers)")
    print(f"[INFO] context: {plan.context}, table: {plan.table_placement}")
    rows = [
        _row("SSD total", plan.ssd_bytes),
        _row("VRAM max", plan.max_vram_bytes),
        _row("VRAM min", plan.min_vram_bytes),
        _row("RAM total", plan.ram_bytes),
        _row("GPU weights max", plan.weights_vram_bytes),
        _row("GPU weights min", plan.min_weight_bytes),
        _row("CPU experts", plan.cpu_expert_bytes),
        _row("Token embedding (RAM)", plan.token_embedding_bytes),
        _row("KV cache", plan.kv_bytes),
        _row("GPU compute", plan.compute_bytes),
        _row("GPU runtime", plan.runtime_bytes),
        _row("Host overhead", plan.host_bytes),
    ]
    if plan.table_bytes:
        rows.append(_row(f"table ({plan.table_placement})", plan.table_bytes))
    print(render_table(rows, ("component", memory_units.memory_unit().value)))
    print(f"[INFO] active GPU weights min: {memory_units.format_memory(plan.min_weight_bytes, decimals=2)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.table is not None and args.table_gb is not None:
        parser.error("choose --table or --table-gb, not both")
    if args.check and not args.write_future_page:
        parser.error("--check requires --write-future-page")
    if args.future:
        try:
            _print_future(FUTURE_MODELS, args.context)
        except (OSError, ValueError) as error:
            print(f"[FAIL] {error}")
            return 1
        return 0
    if args.write_future_page:
        try:
            return publish(
                FUTURE_PAGE,
                _render_future_page(FUTURE_MODELS),
                args.check,
                "python -m src.tools.reporting.model_memory --write-future-page",
            )
        except (OSError, ValueError) as error:
            print(f"[FAIL] {error}")
            return 1
    return _run_gguf(parser, args)


if __name__ == "__main__":
    raise SystemExit(main())
