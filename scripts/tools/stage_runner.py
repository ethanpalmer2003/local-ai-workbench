"""Stage fingerprints, then run long stages one at a time behind a single progress bar."""

import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from tqdm import tqdm

from scripts.config import project_config as project_cfg
from scripts.config.shared import live_stamp, stage_times
from scripts.launchers import launch_util
from scripts.shared import staleness
from scripts.shared.file_sets import maintained_files
from scripts.shared.tables import render_table


def _stage_files() -> dict[str, list[Path]]:
    """The files each hashed stage reads, shared by its fingerprint and its manifest."""
    files = maintained_files()
    python = [path for path in files if path.suffix == ".py"]
    updaters = [
        path
        for path in files
        if path.is_relative_to(project_cfg.SCRIPTS_DIR / "download") or path.is_relative_to(project_cfg.CONFIG_DIR)
    ]
    return {
        "frameworks": updaters,
        "models": [path for path in updaters if path.suffix == ".py"],
        "gate": files,
        "suite": python,
    }


def stage_fingerprints() -> dict[str, str]:
    """What each stage reads, hashed: a stage whose digest still matches is skipped.

    a requested build is explicit, so it is never
    skipped for an unchanged fingerprint
    """
    digests = {key: staleness.fingerprint(paths, project_cfg.BASE_DIR) for key, paths in _stage_files().items()}
    digests["build"] = ""
    live = live_stamp.fingerprint()
    digests["launchers"] = live
    digests["backends"] = live
    return digests


def _stage_manifests() -> dict[str, dict[str, str]]:
    """Per-file digests behind each stage fingerprint, so a stale verdict names its files."""
    return {key: staleness.manifest(paths, project_cfg.BASE_DIR) for key, paths in _stage_files().items()}


STEP_RE = re.compile(r"^=== (.+) ===$")
PROGRESS_RE = re.compile(r"^\[PROGRESS\] \S+ \[[#-]*\] (\d+)/(\d+)(?: (.*))?$")
SKIP_RE = re.compile(r"^\[SKIP\] (\S+):")
SHOWN_RE = re.compile(r"^\[(?:OK|FAIL|WARN|ERROR|SKIP|TIME|START|RESULTS)\]")
BAR_FORMAT = "{desc:>12} {percentage:3.0f}%|{bar:26}| {n:.0f}/{total:.0f}s  {postfix}"
TIMEOUT = object()
LIMIT_FACTOR = 2.0
MINIMUM_LIMIT = 120.0


@dataclass(frozen=True)
class Stage:
    """digest of what the stage reads. With it, a stage whose inputs are unchanged is skipped.

    per-file digests behind the fingerprint, so a stale
    verdict can name the files that moved
    """

    key: str
    module: str
    typical: float
    high: float
    arguments: tuple[str, ...] = ()
    stream: bool = False
    limit: float | None = None
    fingerprint: str = ""
    manifest: tuple[tuple[str, str], ...] = ()


def _limit_for(stage: Stage) -> float:
    """Wall-clock cap for one stage: an explicit limit, else twice the high mark, never tiny."""
    if stage.limit is not None:
        return stage.limit
    return max(MINIMUM_LIMIT, stage.high * LIMIT_FACTOR)


@dataclass
class Result:
    key: str
    status: str
    seconds: float
    note: str = ""
    log: Path | None = None
    fingerprint: str = ""
    manifest: tuple[tuple[str, str], ...] = ()


@dataclass
class _Live:
    """What the running child has reported so far."""

    fraction: float = 0.0
    note: str = ""
    skipped: bool = False


def _command(stage: Stage) -> list[str]:
    return [sys.executable, "-m", stage.module, *stage.arguments]


def _parse_progress(line: str) -> tuple[int, int, str] | None:
    """`[PROGRESS] launchers [###-] 3/6 sdcpp` -> (3, 6, 'sdcpp')."""
    match = PROGRESS_RE.match(line)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), (match.group(3) or "").strip()


def _skipped(line: str) -> str | None:
    """The stage key on a whole-stage skip line, otherwise None."""
    match = SKIP_RE.match(line)
    return match.group(1) if match else None


def _echoed(line: str) -> bool:
    """Stream mode shows every child line. Blank separators count, progress lines do not."""
    return not PROGRESS_RE.match(line)


def _consume(line: str, live: _Live, bar: tqdm[Any], stage: Stage, show: bool = True) -> None:
    key = _skipped(line)
    if key == stage.key:
        live.skipped = True
        live.fraction = 1.0
        if show:
            bar.write(line)
        return
    progress = _parse_progress(line)
    if progress is not None:
        done, total, name = progress
        live.fraction = done / total
        live.note = f"{done}/{total} {name}".strip()
        return
    step = STEP_RE.match(line)
    if step:
        live.note = step.group(1).strip().lower()
        return
    if show and SHOWN_RE.match(line):
        bar.write(line)


def _refresh(bar: tqdm[Any], stage: Stage, prefix: float, live: _Live, started: float) -> None:
    elapsed = time.perf_counter() - started
    fraction = max(live.fraction, elapsed / stage.typical)
    slow = " SLOW" if elapsed > stage.high else ""
    bar.n = prefix + stage.typical * min(fraction, 1.0)
    bar.set_description(stage.key)
    bar.set_postfix_str(f"{live.note} {elapsed:.0f}s{slow}".strip())
    bar.refresh()


def _reader(stream, lines: queue.Queue[str | None]) -> None:
    if stream is None:
        lines.put(None)
        return
    for row in stream:
        for part in row.replace("\r", "\n").splitlines():
            lines.put(part)
    lines.put(None)


def _tail(path: Path, count: int = 12) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-count:]
    except OSError:
        return []


def _overdue(process: subprocess.Popen[Any], stage: Stage, started: float, bar: tqdm[Any]) -> bool:
    """Stop a child that outlived its cap. True once the tree has been asked to die."""
    limit = _limit_for(stage)
    if time.perf_counter() - started <= limit:
        return False
    bar.write(f"[FAIL] {stage.key}: still running after {limit:.0f} s; stopping it")
    launch_util.stop_process(process, stage.key)
    return True


def _wait_for_exit(process: subprocess.Popen[Any], stage: Stage, started: float, bar: tqdm[Any]) -> tuple[int, bool]:
    """The child's exit code and whether its cap stopped it.

    A child can close its output and keep running, which ends the reader without ending the process, so the
    wait still needs the same cap the polling loop applies.
    """
    killed = False
    while True:
        try:
            return process.wait(timeout=0.2), killed
        except subprocess.TimeoutExpired:
            if not _overdue(process, stage, started, bar):
                continue
            killed = True
            return process.wait(), killed


@dataclass
class _Pump:
    """One line at a time: echo it, track progress, and stop a child that outlived its cap."""

    process: subprocess.Popen[Any]
    stage: Stage
    log: Any
    bar: Any
    started: float
    stream: bool
    live: _Live
    killed: bool = False
    drained: float | None = None

    def feed(self, line: object) -> bool:
        """a surviving grandchild can hold the pipe open. Stop once the output is drained."""
        if line is None:
            return True
        if line is TIMEOUT:
            self.killed = self.killed or _overdue(self.process, self.stage, self.started, self.bar)
            if self.process.poll() is None:
                return False
            self.drained = self.drained or time.perf_counter() + 2.0
            return time.perf_counter() > self.drained
        if not isinstance(line, str):
            return True
        self.log.write(line + "\n")
        if self.stream and _echoed(line):
            self.bar.write(line)
        _consume(line, self.live, self.bar, self.stage, show=not self.stream)
        return False


def _run_stage(stage: Stage, log_path: Path, bar: tqdm[Any], prefix: float, stream: bool) -> Result:
    started = time.perf_counter()
    live = _Live()
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "AI_TEST_TITLE": stage.key}
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            _command(stage),
            cwd=project_cfg.BASE_DIR,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        lines: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=_reader, args=(process.stdout, lines), daemon=True).start()
        pump = _Pump(process, stage, log, bar, started, stream, live)
        while True:
            try:
                line = lines.get(timeout=0.2)
            except queue.Empty:
                line = TIMEOUT
            if pump.feed(line):
                break
            _refresh(bar, stage, prefix, live, started)
        code, killed_waiting = _wait_for_exit(process, stage, started, bar)
        seconds = time.perf_counter() - started
    killed = pump.killed or killed_waiting
    status = "skipped" if live.skipped and not code else ("failed" if code or killed else "ok")
    if killed:
        note = f"timed out after {_limit_for(stage):.0f} s"
        bar.write(f"[FAIL] {stage.key}: {note}; tail of {log_path.name}")
        for row in _tail(log_path):
            bar.write(f"  | {row}")
        bar.write(f"[LOG] full output: {log_path}")
        return Result(stage.key, status, seconds, note, log_path)
    if status == "failed":
        bar.write(f"[FAIL] {stage.key}: exit {code}; tail of {log_path.name}")
        for row in _tail(log_path):
            bar.write(f"  | {row}")
        bar.write(f"[LOG] full output: {log_path}")
    return Result(stage.key, status, seconds, live.note, log_path)


def _describe(result: Result, stage: Stage, budget: bool = False) -> str:
    if result.status == "skipped":
        return f"[SKIP] {stage.key}: {result.seconds:.1f} s, unchanged since the last pass"
    if result.status == "failed":
        return f"[FAIL] {stage.key}: {result.seconds:.1f} s (expected under {stage.high:.0f} s)"
    if stage.high and result.seconds > stage.high:
        return f"[WARN] {stage.key}: {result.seconds:.1f} s, above the expected {stage.high:.0f} s"
    suffix = f" (under {stage.high:.0f} s)" if budget else ""
    return f"[OK] {stage.key}: {result.seconds:.1f} s{suffix}"


def _mark(result: Result, stage: Stage) -> str:
    if result.status == "cached":
        return "CACHE"
    if result.status == "skipped":
        return "SKIP"
    if result.status == "failed":
        return "FAIL"
    return "SLOW" if stage.high and result.seconds > stage.high else "OK"


def _summary(results: list[Result], stages: tuple[Stage, ...]) -> None:
    if len(results) < 2:
        return
    by_key = {stage.key: stage for stage in stages}
    rows = [
        (result.key, _mark(result, by_key[result.key]), f"{result.seconds:.1f} s", f"{by_key[result.key].high:.0f} s")
        for result in results
    ]
    spent = sum(result.seconds for result in results)
    budget = sum(by_key[result.key].high for result in results)
    rows.append(("total", "", f"{spent:.1f} s", f"{budget:.0f} s"))
    print()
    print(render_table(rows, ("stage", "result", "time", "expected under")))


def runs_dir(title: str) -> Path:
    """Where one runner's stage logs live, so a later reader can date the run and repeat it."""
    return project_cfg.STATE_DIR / "shared" / "logs" / "runs" / title


def _previous_summaries(title: str, root: Path | None = None) -> list[dict[str, Any]]:
    """Every recorded run of this title, newest last, for the cache comparison."""
    folder = runs_dir(title) if root is None else root
    summaries: list[dict[str, Any]] = []
    for path in sorted(folder.glob("*/summary.json")) if folder.is_dir() else []:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(payload, dict):
            summaries.append(payload)
    return summaries


def _cached_stage(title: str, stage: Stage, root: Path | None = None) -> str | None:
    """Where the last passing record of this stage still matches its inputs, else None."""
    if not stage.fingerprint:
        return None
    for summary in reversed(_previous_summaries(title, root)):
        for row in summary.get("stages") or []:
            if row.get("key") != stage.key:
                continue
            if row.get("status") in ("ok", "skipped", "cached") and staleness.matched(
                str(row.get("fingerprint") or ""), stage.fingerprint
            ):
                return str(summary.get("created") or "the last run")
            return None
    return None


def _previous_manifest(title: str, key: str, root: Path | None = None) -> dict[str, str]:
    """The manifest the newest recorded run stored for one stage, or {} when none did."""
    for summary in reversed(_previous_summaries(title, root)):
        for row in summary.get("stages") or []:
            if row.get("key") == key:
                recorded = row.get("manifest")
                return dict(recorded) if isinstance(recorded, dict) else {}
    return {}


def _write_summary(log_dir: Path, title: str, results: list[Result], stages: tuple[Stage, ...]) -> None:
    """One JSON record beside the logs: when this run happened and what every stage returned.

    A log holds the child's output, not its verdict, so a reader that was not in this terminal had no way
    to tell a passing run from an abandoned one.
    """
    by_key = {stage.key: stage for stage in stages}
    payload = {
        "title": title,
        "created": datetime.now().isoformat(timespec="seconds"),
        "total_seconds": round(sum(result.seconds for result in results), 1),
        "stages": [
            {
                "key": result.key,
                "status": result.status,
                "seconds": round(result.seconds, 1),
                "high": by_key[result.key].high,
                "fingerprint": result.fingerprint,
                "manifest": dict(result.manifest),
            }
            for result in results
        ],
    }
    (log_dir / "summary.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _safe_console(streams: tuple[object, ...] | None = None) -> None:
    """Replace characters the console encoding cannot show instead of failing the stage."""
    for stream in (sys.stdout, sys.stderr) if streams is None else streams:
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")


def _run(
    stages: tuple[Stage, ...],
    title: str = "stages",
    stream: bool = False,
    fingerprint_after: Callable[[str], str] | None = None,
    manifest_after: Callable[[str], dict[str, str]] | None = None,
    *,
    log_root: Path | None = None,
    run_stage: Callable[..., Result] | None = None,
) -> list[Result]:
    """Run every stage in order behind one bar and print a per-stage summary.

    `stream` keeps every child line, progress lines excepted, instead of only the tagged ones.
    `fingerprint_after` re-reads a stage's inputs after it runs. A stage that changes what a later
    stage reads, such as a framework update changing installed builds, records the state it left
    instead of the one it found. `manifest_after` re-reads the per-file digests the same way. A
    stage that runs because its fingerprint moved names the changed inputs against the previous
    manifest.
    """
    if not stages:
        return []
    _safe_console()
    total = sum(stage.typical for stage in stages)
    root = runs_dir(title) if log_root is None else log_root
    log_dir = root / datetime.now().strftime("%Y%m%d-%H%M%S")
    log_dir.mkdir(parents=True, exist_ok=True)
    results: list[Result] = []
    execute = _run_stage if run_stage is None else run_stage
    with tqdm(total=total, unit="s", ascii=True, desc=title, bar_format=BAR_FORMAT) as bar:
        prefix = 0.0
        for stage in stages:
            cached_at = None if live_stamp.forced() else _cached_stage(title, stage, root)
            if cached_at is not None:
                bar.write(f"[SKIP] {stage.key}: unchanged since {cached_at}")
                results.append(Result(stage.key, "cached", 0.0, fingerprint=stage.fingerprint, manifest=stage.manifest))
                prefix += stage.typical
                bar.n = prefix
                bar.refresh()
                continue
            if stage.manifest:
                previous = _previous_manifest(title, stage.key, root)
                if previous:
                    changed = staleness.changed_since(previous, dict(stage.manifest))
                    if changed:
                        shown = ", ".join(changed[:5])
                        suffix = f" (+{len(changed) - 5} more)" if len(changed) > 5 else ""
                        bar.write(f"[STALE] {stage.key}: changed inputs: {shown}{suffix}")
            result = execute(stage, log_dir / f"{stage.key}.log", bar, prefix, stream or stage.stream)
            result.fingerprint = fingerprint_after(stage.key) if fingerprint_after else stage.fingerprint
            result.manifest = tuple(sorted(manifest_after(stage.key).items())) if manifest_after else stage.manifest
            bar.write(_describe(result, stage, budget=len(stages) == 1))
            results.append(result)
            prefix += stage.typical
            bar.n = prefix
            bar.refresh()
    _summary(results, stages)
    _write_summary(log_dir, title, results, stages)
    print(f"[LOG] {log_dir}")
    return results


FLAGS = ("--stage-title", "--stage-known", "--stage-typical", "--stage-high", "--stage-limit")


def _stage_from_argv(argv: list[str]) -> Stage:
    """One-stage form: `MODULE [ARGS...] [--stage-known KEY | --stage-typical S --stage-high S]`."""
    if not argv:
        raise SystemExit("[FAIL] usage: python -m scripts.tools.stage_runner MODULE [ARGS...]")
    module = argv[0]
    title = module.rsplit(".", 1)[-1]
    typical: float | None = None
    high: float | None = None
    limit: float | None = None
    child: list[str] = []
    index = 1
    while index < len(argv):
        flag = argv[index]
        if flag not in FLAGS:
            child.append(flag)
            index += 1
            continue
        if index + 1 >= len(argv):
            raise SystemExit(f"[FAIL] {flag} needs a value")
        value = argv[index + 1]
        if flag == "--stage-title":
            title = value
        elif flag == "--stage-known":
            title = value
            typical, high = stage_times.typical(value), float(stage_times.high(value))
        elif flag == "--stage-typical":
            typical = float(value)
        elif flag == "--stage-limit":
            limit = float(value)
        else:
            high = float(value)
        index += 2
    return Stage(title, module, typical or 60.0, high or 600.0, tuple(child), limit=limit)


def main(argv: list[str] | None = None) -> int:
    """Wrap one long command in the shared progress bar, keeping its output."""
    stage = _stage_from_argv(sys.argv[1:] if argv is None else argv)
    results = _run((stage,), title=stage.key, stream=True)
    return 0 if all(result.status != "failed" for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
