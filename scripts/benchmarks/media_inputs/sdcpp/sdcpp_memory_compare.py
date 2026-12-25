"""Vulkan CPU offload and VAE tile trade-offs at matched generation settings.

the variant names only the text-encoder switch and its
flags. The device is resolved per run
"""

import argparse
import json
import re
import statistics
import time
from typing import Any

from scripts.benchmarks.media_inputs.sdcpp.sdcpp_backend_compare import arm, preflight
from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.benchmarks.shared.reporting import report_run
from scripts.config import launcher_base as base_cfg
from scripts.launchers.runtime import gpu_selection, shared_gpu
from scripts.shared import consent

VARIANTS = {
    "baseline": ("", ()),
    "text-encoder-cpu": (",te=cpu", ()),
    "vae-tile-512": ("", ("--vae-tiling", "--vae-tile-size", "512x512")),
    "vae-tile-256": ("", ("--vae-tiling", "--vae-tile-size", "256x256")),
    "cpu-weights-budget-8": ("", ("--offload-to-cpu", "--max-vram", "8")),
    "text-cpu-and-vae-512": (",te=cpu", ("--vae-tiling", "--vae-tile-size", "512x512")),
}


def _variant_args(name: str, device_id: str) -> list[str]:
    """The variant's flags with `--backend` naming the tracked adapter's own id."""
    text_encoder, extra = VARIANTS[name]
    return ["--backend", f"{device_id}{text_encoder}", *extra]


def _summarize(result: dict[str, Any], folder: RunPaths) -> dict[str, Any]:
    payload = json.loads((folder.artifacts / "resources.json").read_text())
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object")
    memory = payload.get("vram", {})
    if not isinstance(memory, dict):
        raise ValueError("Expected a VRAM object in resources.json")
    rows = [
        json.loads(line)
        for log in sorted(folder.logs.glob("vram-*.jsonl"))
        if log.name != "vram-adapter.jsonl"
        for line in log.read_text().splitlines()
    ]
    values = [
        row["memory"]["process_used_mb"] / 1024
        for row in rows
        if row["stage"] == "measured" and row.get("memory") and row["memory"].get("process_used_mb") is not None
    ]
    native_log = (folder.logs / "server.log").read_text(errors="replace")
    workspace = [float(value) for value in re.findall(r"vae compute buffer size: ([\d.]+) MB\(VRAM\)", native_log)]
    resources = result.get("resources", {}).get("phases", {}).get("measured", {})
    return {
        "variant": result["variant"],
        "status": result["status"],
        "seconds": result.get("median_seconds"),
        "measured_median_vram_gib": statistics.median(values) if values else None,
        "measured_mean_vram_gib": statistics.mean(values) if values else None,
        "measured_peak_vram_gib": max(values) if values else None,
        "whole_arm_peak_vram_gib": (
            max(
                p["peak_process_used_mb"]
                for backend in memory["backends"].values()
                for p in backend["processes"]
                if p.get("peak_process_used_mb") is not None
            )
            / 1024
        ),
        "measured_vram_samples": len(values),
        "peak_process_rss_gib": result["ram"]["peak_process_rss_bytes"] / 2**30,
        "minimum_free_ram_gib": result["ram"]["minimum_available_gib"],
        "native_vae_workspace_mb": max(workspace) if workspace else None,
        "server_cpu_percent_machine": resources.get("process_cpu_percent_machine"),
        "system_cpu_percent": resources.get("system_cpu_percent"),
        "system_disk_read_bytes_per_second": resources.get("system_disk_read_bytes_per_second"),
        "system_disk_write_bytes_per_second": resources.get("system_disk_write_bytes_per_second"),
        "process_io_read_bytes_delta": resources.get("process_io_read_bytes_delta"),
        "process_io_write_bytes_delta": resources.get("process_io_write_bytes_delta"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variants", nargs="+", choices=tuple(VARIANTS), default=list(VARIANTS))
    args = parser.parse_args()
    if len(args.variants) != len(set(args.variants)):
        parser.error("Variant names must be unique within a run")
    context = preflight()
    output = BenchmarkPaths(__file__).new_run()
    print(f"[OUTPUT] {output.root}", flush=True)
    deadline = time.monotonic() + 900
    summaries = []
    with report_run(
        output,
        "sdcpp/sdcpp_memory_compare",
        "image",
        settings={
            "execution_context": context,
            "guards": {"whole_run_seconds": BENCHMARK_SECONDS},
            "model_profile": base_cfg.SDCPP_SERVICE.model,
            "model_path": base_cfg.SDCPP_SERVER_ARGS["m"],
            "variants": {name: VARIANTS[name] for name in args.variants},
            "seed": 42,
            "rng": "cpu",
            "threads": 8,
            "warmup_images_per_variant": 1,
            "measured_images_per_variant": 2,
            "controls": "same Vulkan release, model, 1024x1024, 25 steps, Euler A, CFG 4, CLIP skip 2; fresh server "
            "per variant; same two measured prompts across variants",
            "prompt_cache": "warmup and both measured prompts differ, including between measured requests; CPU encoder "
            "work not hidden by exact-prompt reuse",
            "convolution": "direct convolution fixed on to prevent autotuning confounds",
            "limits": "single ordered screen; OS/shader caches not reset; sampled backend process peaks can miss "
            "short transients; no broad quality ranking",
        },
    ) as report:
        device_id = gpu_selection.device_for_binary(shared_gpu.server_exe()).id
        for variant in args.variants:
            arguments = _variant_args(variant, device_id)
            folder = RunPaths(output.root / variant)
            folder.create()
            print(f"[VARIANT] {variant}", flush=True)
            result = arm(
                "vulkan",
                folder,
                context,
                deadline,
                (*arguments, "--conv-direct", "on", "--verbose"),
                fresh_prompts=True,
                fast_adapter_sampling=True,
            )
            result["variant"] = variant
            report.results.append(result)
            report.save(output)
            if result["status"] != "completed":
                report.status = "failed"
                raise RuntimeError(f"{variant} failed; inspect logs before continuing")
            summary = _summarize(result, folder)
            summaries.append(summary)
            (output.artifacts / "summary.json").write_text(json.dumps(summaries, indent=2) + "\n")
            print("[SUMMARY] " + json.dumps(summary), flush=True)
    print(f"[RESULTS] {output.artifacts}", flush=True)


if __name__ == "__main__":
    consent.require(BENCHMARK_SECONDS)
    main()
