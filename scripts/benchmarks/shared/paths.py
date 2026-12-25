"""Shared paths and evidence layout for benchmark runs.

runs this process created are still being written by their owners, so replacement never touches
  them: only runs from earlier processes are superseded by a new run landing
"""

import contextlib
import json
import re
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.launchers.runtime.gpu_memory import get_gpu_memory_snapshot
from scripts.shared.file_sets import tracked_files
from scripts.shared.platform import api as platform_api
from scripts.shared.retention import KEEP_BENCHMARK_RUNS

MEDIA_INPUT_AREAS = frozenset({"sdcpp", "comfyui"})


@lru_cache(maxsize=1)
def _platform_segment(snapshot: Callable[[], Any] | None = None) -> str:
    """The OS and adapter-size folder every new run sorts under, so cross-OS evidence never mixes.

    Recorded execution context and VRAM baselines inside each report carry the fuller hardware picture.
    """
    read = get_gpu_memory_snapshot if snapshot is None else snapshot
    current = read()
    size = "nogpu" if current is None or current.total_mb is None else f"{round(current.total_mb / 1024)}gb"
    return f"{platform_api.TARGET}-{size}"


@lru_cache(maxsize=1)
def cited_run_ids() -> frozenset[str]:
    """Run ids a tracked file names, so evidence behind a written decision is never auto-replaced.

    Unreadable in a disposable copy with no git history: there the answer is none.
    """
    cited: set[str] = set()
    try:
        paths = tracked_files()
    except Exception:
        return frozenset()
    for path in paths:
        if path.suffix not in {".md", ".py", ".json", ".yaml", ".txt"}:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        cited.update(re.findall(r"\b1\d{16,19}\b", text))
    return frozenset(cited)


_PROCESS_START_NS = time.time_ns()


def _prune_group(outcome: Path, keep: int, *, cited: frozenset[str] | None = None) -> None:
    """Replace superseded runs in one outcome folder as a new run lands.

    The newest `keep` epoch runs from earlier processes stay, plus any run a tracked file cites.
    Empty date folders left behind go too. The push-time cleanup pruner remains the backstop.
    """
    try:
        days = [entry for entry in outcome.iterdir() if entry.is_dir()]
    except OSError:
        return
    runs: list[Path] = []
    for day in days:
        try:
            runs.extend(
                entry for entry in day.iterdir() if entry.is_dir() and entry.name.isdigit() and len(entry.name) >= 15
            )
        except OSError:
            continue
    cited_ids = cited_run_ids() if cited is None else cited
    previous = [run for run in runs if int(run.name) < _PROCESS_START_NS]
    for run in sorted(previous, key=lambda path: path.name, reverse=True)[keep:]:
        if run.name not in cited_ids:
            shutil.rmtree(run, ignore_errors=True)
    for day in days:
        with contextlib.suppress(OSError):
            day.rmdir()


def dated_run(base: Path, stamp: str | None = None) -> Path:
    """A run folder under its date, so a day of evidence is one folder and retention is a calendar rule."""
    return base / date.today().strftime("%Y-%m-%d") / (stamp or str(time.time_ns()))


def _grouped(relative: Path) -> Path:
    """Personal media/chat areas nest under media_inputs/ so their evidence stays apart from core runs."""
    if relative.parts and relative.parts[0] in MEDIA_INPUT_AREAS:
        return Path("media_inputs") / relative
    return relative


class Outcome(StrEnum):
    VERIFIED = "verified"
    NO_GAIN = "no-gain"
    INCONCLUSIVE = "inconclusive"
    SUPERSEDED = "superseded"
    UNREVIEWED = "unreviewed"


@dataclass(frozen=True)
class RunPaths:
    root: Path

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def artifacts(self) -> Path:
        return self.root / "artifacts"

    @property
    def temp(self) -> Path:
        return self.root / "temp"

    def write_report(self, payload: dict[str, Any]) -> None:
        """default=str: a report may carry a Path from a caller's settings. The text is the record."""
        vram = (self.artifacts / "vram.json").exists()
        resources = (self.artifacts / "resources.json").exists()
        if vram:
            payload.setdefault("vram_file", "vram.json")
        if resources:
            payload.setdefault("resources_file", "resources.json")
        if self.root.parent.name in Outcome:
            payload.setdefault("outcome", self.root.parent.name)
        seconds = payload.get("total_seconds")
        elapsed = (
            f"{seconds:.3f} seconds (including startup and cleanup)"
            if seconds is not None
            else "unknown (not recorded)"
        )
        (self.artifacts / "report.json").write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
        (self.artifacts / "report.md").write_text(
            f"# {payload['name']}\n\nCategory: {payload['category']}\n\nOutcome: {payload.get('outcome', 'unreviewed')}\n\n"
            f"Status: {payload['status']}\n\n"
            f"Reasoning: {payload.get('reasoning', 'unknown (not recorded)')}\n\n"
            f"Elapsed: {elapsed}.\n\n"
            "Detailed results and timings are in this artifacts folder; server/tool logs are in ../logs/.\n"
            + ("\n- [VRAM baseline, process usage and sampled peaks](vram.json).\n" if vram else "")
            + ("\n- [Full RAM, CPU and SSD resource usage](resources.json).\n" if resources else ""),
            encoding="utf-8",
        )

    def create(self) -> None:
        for directory in (self.logs, self.artifacts, self.temp):
            directory.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class BenchmarkPaths:
    source: str

    @property
    def root(self) -> Path:
        return project_cfg.SCRIPTS_DIR / "benchmarks"

    @property
    def relative_source(self) -> Path:
        return Path(self.source).resolve().relative_to(self.root)

    @property
    def output(self) -> Path:
        return project_cfg.BENCHMARK_OUTPUT_DIR / _grouped(self.relative_source).with_suffix("")

    def new_run(
        self,
        outcome: Outcome = Outcome.UNREVIEWED,
        *,
        output_root: Path | None = None,
        snapshot: Callable[[], Any] | None = None,
    ) -> RunPaths:
        relative = self.relative_source.with_suffix("")
        base = self.output if output_root is None else output_root / _grouped(self.relative_source).with_suffix("")
        platform_root = base / _platform_segment(snapshot)
        run = RunPaths(dated_run(platform_root / outcome))
        run.create()
        _prune_group(platform_root / outcome, KEEP_BENCHMARK_RUNS)
        guide = platform_root / outcome / "README.md"
        if not guide.exists():
            guide.write_text(
                f"# {relative.stem}: {outcome}\n\nRuns in this folder have outcome `{outcome}`.\n\n"
                "Each run uses logs/, artifacts/, and temp/. Open artifacts/report.md for status and evidence.\n",
                encoding="utf-8",
            )
        run.write_report(
            {
                "name": relative.as_posix(),
                "category": relative.parts[0],
                "status": "unreviewed",
                "total_seconds": None,
                "outcome": str(outcome),
            }
        )
        return run
