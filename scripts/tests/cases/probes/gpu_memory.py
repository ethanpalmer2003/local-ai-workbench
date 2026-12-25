"""Read-only shared GPU monitor validation. Never starts a model server."""

import argparse
import json
import os
import threading
import time

from scripts.benchmarks.shared.resources import resource_evidence
from scripts.launchers.runtime.gpu_memory import GpuMemoryMonitor
from scripts.launchers.runtime.resources import start_resource_watcher, summarize_resources
from scripts.shared.timing import timed
from scripts.tests.shared.paths import CasePaths


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pid", type=int, default=os.getpid(), help="Existing process to observe (default: this probe)"
    )
    parser.add_argument("--seconds", type=float, default=10)
    args = parser.parse_args()
    if not 0 < args.seconds <= 60:
        parser.error("seconds must be greater than zero and at most 60")
    paths = CasePaths(__file__).new_run()
    started = time.monotonic()
    resource_stop = threading.Event()
    resource_samples: list[dict[str, object]] = []
    resource_thread = start_resource_watcher(
        None, args.pid, resource_stop, resource_samples, float("inf"), lambda: "probe", started
    )
    try:
        with GpuMemoryMonitor(args.pid, paths.logs / "vram.jsonl") as monitor:
            time.sleep(args.seconds)
    finally:
        resource_stop.set()
        resource_thread.join(timeout=5)
    summary = monitor.summary()
    host = summarize_resources(resource_samples)
    (paths.artifacts / "resources.json").write_text(
        json.dumps(resource_evidence(vram={"adapter": summary}, host=host), indent=2) + "\n", encoding="utf-8"
    )
    (paths.logs / "resources.json").write_text(json.dumps(resource_samples, indent=2) + "\n", encoding="utf-8")
    paths.write_report(
        {
            "name": "Read-only shared GPU monitor validation",
            "category": "probes",
            "status": summary["status"],
            "pid": args.pid,
            "total_seconds": time.monotonic() - started,
            "resources": host,
            "reasoning": "OS counters only; target-process allocation can be null without an active GPU workload.",
        }
    )
    print(f"[OUTPUT] {paths.root}")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    with timed("GPU monitor validation"):
        main()
