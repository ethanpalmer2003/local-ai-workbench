"""Shared report and synthesis helpers for live probes."""

import json
import time
from collections.abc import Callable, Iterable
from typing import Any


def write_resource_reports(
    report: dict[str, Any], watchers: Iterable[Any], samples: dict[str, Any], memory: Any, paths: Any
) -> None:
    """Join resource watchers and write unified VRAM and host resource reports."""
    from scripts.benchmarks.shared.resources import resource_evidence

    for watcher in watchers:
        watcher.join(timeout=3)
    report["resources"] = {name: _summarize(rows) for name, rows in samples.items()}
    (paths.logs / "resources.json").write_text(json.dumps(samples, indent=2) + "\n")
    evidence = resource_evidence(
        vram={"adapter": memory.summary()}, host=report["resources"], context=report.get("execution_context")
    )
    (paths.artifacts / "resources.json").write_text(json.dumps(evidence, indent=2) + "\n")


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    from scripts.launchers.runtime.resources import summarize_resources

    return summarize_resources(rows)


def synthesize_chunks(
    chunks: list[str],
    *,
    timeout: float,
    speech_request: Callable[[str, float], dict[str, Any]],
    underruns_for: Callable[[list[dict[str, float]], float], int],
) -> tuple[bytearray, list[dict[str, Any]], int, float]:
    """Synthesize one delivery-mode text through the probe speech endpoint."""
    pcm = bytearray()
    requests: list[dict[str, Any]] = []
    underruns = 0
    started = time.perf_counter()
    for index, chunk in enumerate(chunks):
        measured = speech_request(chunk, timeout)
        pcm.extend(measured.pop("pcm"))
        underruns += underruns_for(measured["chunks"], 2.0)
        requests.append({"index": index, "text": chunk, **measured})
    return pcm, requests, underruns, time.perf_counter() - started
