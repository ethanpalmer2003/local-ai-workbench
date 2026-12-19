"""Check that performance runners use the shared timing contract or are classified."""

import argparse
import json

from scripts.config import project_config as cfg

LEGACY_SCOPES = {
    "koboldcpp/drama3_kobold_compare.py": "deferred by user; migration pending",
    "koboldcpp/kobold_stack_vram.py": "resource/integration probe",
    "koboldcpp/kobold_helpers.py": "shared probe helpers; timing values arrive from the runners",
    "llamacpp/hrx/hrx_performance.py": "disabled HRX benchmark, phase import pending",
    "llamacpp/hrx/hrx_tensor_probe.py": "disabled HRX kernel probe",
    "speech/asr/audiocpp_drama3_offload.py": "deferred resource probe",
    "coding_agent/harness_requests.py": "interactive coding-task request capture",
    "inference_engines/benchmark_strata_avalon.py": "paired native-timing screen; both arms report their own server "
    "timings",
    "inference_engines/benchmark_coding_engines.py": "server-native prefill/decode/TTFT per request; no host-side split "
    "to share",
    "inference_engines/retest_llm_engines.py": "functional engine retest; elapsed seconds per check, no ranked throughput",
    "inference_engines/loom_probe.py": "functional registration probe; no ranked throughput",
    "amalgamate_benchmarks.py": "historical artifact aggregation",
}

DELEGATES = {
    "coding_agent/shared/benchmark_backends.py": "Managed setup imported by the shared coding-agent API benchmark",
    "coding_agent/shared/framework_tasks.py": "Task definitions shared by benchmark runners and regression checks",
    "coding_agent/shared/agent_results.py": "Result record and documents; timing values arrive from the shared "
    "lifecycle",
    "media_inputs/sdcpp/sdcpp_memory_compare.py": "Delegates setup and requests to the sd.cpp backend comparison",
    "inference_engines/engines/base.py": "Normalized result contract; no timing implementation",
}


def inventory() -> list[dict[str, str]]:
    root = cfg.SCRIPTS_DIR / "benchmarks"
    rows = []
    for path in sorted(root.rglob("*.py")):
        if path.name == "audit_timing.py" or path.relative_to(root).parts[0] == "shared":
            continue
        text = path.read_text(encoding="utf-8")
        if path.name.startswith("test_") or not any(
            word in text
            for word in (
                "perf_counter(",
                "monotonic(",
                "tokens_per_second",
                "real_time_factor",
                "BenchmarkLifecycle",
                "ResidentHttp",
                "measure_cold_process",
            )
        ):
            continue
        shared = (
            "from scripts.benchmarks.shared.benchmark import" in text
            or "from scripts.benchmarks.shared.resident_http import" in text
        )
        source = path.relative_to(root).as_posix()
        diagnostic = "measure_cold_process" in text or "workflow_timing" in text
        contract = (
            "shared-diagnostic"
            if shared and diagnostic
            else "shared-lifecycle"
            if shared
            else "shared-delegate"
            if source in DELEGATES
            else "legacy-or-functional"
        )
        rows.append(
            {
                "source": source,
                "contract": contract,
                "scope": "Whole process/workflow; loading split unobservable"
                if shared and diagnostic
                else "resident request contract"
                if shared
                else DELEGATES.get(source, LEGACY_SCOPES.get(source, "UNREVIEWED")),
                "ranking": "requires completed resident_request rows"
                if contract in ("shared-lifecycle", "shared-delegate")
                else "excluded; loading split unavailable"
                if diagnostic and shared
                else "excluded; functional/deferred/disabled probe",
            }
        )
    return rows


def unreviewed() -> list[dict[str, str]]:
    """Inventory rows nobody has classified yet: the timing contract's failure list."""
    return [row for row in inventory() if row["scope"] == "UNREVIEWED"]


def main():
    print(json.dumps(inventory(), indent=2))


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    main()
