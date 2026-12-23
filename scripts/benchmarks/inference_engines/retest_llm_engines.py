"""Retest the working or broken LLM engines through their existing entry points."""

import argparse
import json
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.benchmarks.inference_engines import loom_probe
from scripts.benchmarks.shared import preflight
from scripts.benchmarks.shared.paths import dated_run
from scripts.config import project_config as project_cfg
from scripts.shared.progress import progress

BASE = project_cfg.BASE_DIR


@dataclass(frozen=True)
class Retest:
    key: str
    label: str
    status: str
    command: tuple[str, ...]
    probe: str = "command"


def _python(module: str, *args: str) -> tuple[str, ...]:
    return (sys.executable, "-m", module, *args)


RETESTS = (
    Retest(
        "llamacpp",
        "llama.cpp",
        "working",
        _python(
            "scripts.benchmarks.inference_engines.benchmark_coding_engines",
            "--engine",
            "llamacpp",
            "--profile",
            "qwen4",
            "--repeats",
            "1",
            "--tokens",
            "64",
        ),
    ),
    Retest(
        "strata",
        "Strata",
        "working",
        _python(
            "scripts.benchmarks.inference_engines.benchmark_strata_reference",
            "--repeats",
            "1",
            "--cold-tokens",
            "1024",
            "--decode-tokens",
            "32",
            "--cold-output-tokens",
            "8",
        ),
    ),
    Retest(
        "lemonade-kobold",
        "Lemonade and KoboldCpp",
        "working",
        _python("scripts.benchmarks.language.framework_compare", "--backend", "all", "--requests", "1", "--clips", "1"),
    ),
    Retest(
        "hrx", "HRX", "broken", _python("scripts.download.frameworks.llamacpp.hrx.windows.build", "--validate-only")
    ),
    Retest("loom", "Loom", "broken", (), probe="loom"),
)


def _selected(kind: str) -> list[Retest]:
    """The retests a set names. `all` keeps the order in RETESTS."""
    if kind not in ("working", "broken", "all"):
        raise ValueError(f"Unknown retest set: {kind}")
    return [retest for retest in RETESTS if kind in ("all", retest.status)]


def _run_command(retest: Retest, run_dir: Path, *, run: Callable[..., Any] | None = None) -> dict[str, object]:
    started = time.perf_counter()
    runner = subprocess.run if run is None else run
    completed = runner(retest.command, cwd=BASE, check=False)
    return {
        "key": retest.key,
        "label": retest.label,
        "status": "passed" if completed.returncode == 0 else "failed",
        "exit_code": completed.returncode,
        "seconds": round(time.perf_counter() - started, 2),
    }


def _run_loom(retest: Retest, run_dir: Path) -> dict[str, object]:
    """a cached model makes the retest read a registration, which is what a failed lowering shows in.

    the server exits when the AMD device cannot
    open. Staying up is the fix
    """
    started = time.perf_counter()
    logs = run_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    info_exe = project_cfg.FRAMEWORKS_DIR / "loom" / "tools" / project_cfg.exe_name("amdf-info")
    serve_exe = loom_probe.serve_exe()
    if not info_exe.is_file() or not serve_exe.is_file():
        return {
            "key": retest.key,
            "label": retest.label,
            "status": "failed",
            "reason": "Loom is not installed",
            "seconds": round(time.perf_counter() - started, 2),
        }
    info = subprocess.run(
        [str(info_exe), "--device=rdna", "--format=json"],
        cwd=BASE,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    (logs / "amdf-info.json").write_text(info.stdout + info.stderr, encoding="utf-8")
    port = preflight.free_port()
    command = [str(serve_exe), "--device=amdgpu", f"--listen=127.0.0.1:{port}"]
    if loom_probe.MODEL.is_file():
        command.append(f"--model={loom_probe.MODEL}")
    process = subprocess.Popen(command, cwd=BASE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    registrations: list[loom_probe.Registration] = []
    model_probed = loom_probe.MODEL.is_file()
    try:
        read = loom_probe.reader(port)
        wait_started = time.monotonic()
        while read() is None and process.poll() is None and time.monotonic() - wait_started < 20:
            time.sleep(loom_probe.POLL_SECONDS)
        if process.poll() is None and model_probed:
            registrations = loom_probe.await_registration(read)
        output = _collect(process, timeout=20)
        code = process.returncode or 1
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            output = _collect(process, timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            output = _collect(process, timeout=10)
        code = 0
    (logs / "loom-serve.log").write_text(output, encoding="utf-8")
    registered = not model_probed or (bool(registrations) and all(row.state == "ready" for row in registrations))
    return {
        "key": retest.key,
        "label": retest.label,
        "status": "passed" if code == 0 and info.returncode == 0 and registered else "failed",
        "exit_code": code,
        "amdf_info_exit": info.returncode,
        "registrations": [row.__dict__ for row in registrations],
        "seconds": round(time.perf_counter() - started, 2),
    }


def _collect(process: subprocess.Popen[str], timeout: float) -> str:
    output, _ = process.communicate(timeout=timeout)
    return output or ""


def _run(kind: str) -> int:
    """a verdict without its date reads as current later. The doc row quotes this one."""
    retests = _selected(kind)
    if not retests:
        print(f"[FAIL] no {kind} retest is configured")
        return 2
    run_dir = dated_run(project_cfg.BENCHMARK_OUTPUT_DIR / "inference_engines" / "retest" / kind)
    run_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, object] = {"set": kind, "started": time.time(), "results": []}
    results: list[dict[str, object]] = []
    recorded = time.strftime("%Y-%m-%d")
    for retest in progress(retests, "retest"):
        result = _run_loom(retest, run_dir) if retest.probe == "loom" else _run_command(retest, run_dir)
        result["recorded"] = recorded
        results.append(result)
        print(f"[{str(result['status']).upper()}] {retest.label}: {result['seconds']} s as of {recorded}", flush=True)
    report["results"] = results
    report["passed"] = all(row["status"] == "passed" for row in results)
    (run_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\n[workbench] report: {run_dir / 'report.json'}")
    return 0 if report["passed"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--set",
        choices=("broken", "working", "all"),
        default="broken",
        help="Which engines to retest. Broken is the default.",
    )
    parser.add_argument("--check", action="store_true", help="Print the plan and exit without running it.")
    args = parser.parse_args(argv)
    if args.check:
        for retest in _selected(args.set):
            print(f"[INFO] {retest.status}: {retest.label}")
        return 0
    return _run(args.set)


if __name__ == "__main__":
    raise SystemExit(main())
