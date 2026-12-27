"""Run one local model against one prepared exercise workspace, then grade it.

Bug hunt and feature implementation share this runner. The caller names the task, prompt and report
shape. The runner applies the Pi guard, endpoint context floor, timed agent process and grading with
the agent's changes preserved.
"""

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import requests

from scripts.benchmarks.coding_agent.shared.benchmark_agents import client_command, configure_python_env
from scripts.benchmarks.coding_agent.shared.benchmark_backends import BenchmarkEndpoint
from scripts.benchmarks.exercise.sandbox import (
    VENV_PYTHON,
    Workspace,
    changed_paths,
    run_command,
    run_python,
    tree_manifest,
)
from scripts.benchmarks.shared.benchmark import measure_cold_process
from scripts.benchmarks.shared.paths import RunPaths
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.shared import contexts
from scripts.launchers import launch_util
from scripts.launchers.llamacpp import llamacpp
from scripts.shared import consent

GUARD = """
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { resolve } from "node:path";

const REAL_ROOT = /(?:^|[\\\\/])C:[\\\\/]AI(?:[\\\\/]|$)/i;
const GIT = /\\bgit(?:\\.exe)?\\b/i;
const NETWORK = /\\b(?:curl|wget|Invoke-WebRequest|Invoke-RestMethod|ssh|scp|gh)\\b/i;
const PATH_TOOLS = ["read", "write", "edit", "ls", "find", "rg", "grep"];

function outside(input: string, cwd: string): boolean {
  if (!input) return false;
  if (REAL_ROOT.test(input)) return true;
  return resolve(cwd, input).toLowerCase().startsWith("c:/ai");
}

export default function (pi: ExtensionAPI) {
  pi.on("tool_call", async (event, ctx) => {
    const input = (event.input ?? {}) as Record<string, unknown>;
    if (event.toolName === "bash" || event.toolName === "bg_run") {
      const command = String(input.command ?? "");
      if (GIT.test(command)) return { block: true, reason: "git is unavailable in this exercise" };
      if (REAL_ROOT.test(command)) return { block: true, reason: "stay inside the sandbox" };
      if (NETWORK.test(command)) return { block: true, reason: "network access is off" };
      return undefined;
    }
    if (!PATH_TOOLS.includes(event.toolName)) return undefined;
    const raw = String(input.path ?? input.file ?? input.directory ?? "");
    if (outside(raw, ctx.cwd)) return { block: true, reason: "path is outside the sandbox" };
    return undefined;
  });
}
"""


def _write_guard(home: Path) -> Path:
    """The Pi policy file lives beside the sandbox, never inside it."""
    path = home / "sandbox-guard.ts"
    path.write_text(GUARD, encoding="utf-8", newline="\n")
    return path


def _agent_environment(workspace: Workspace, env: dict[str, str]) -> dict[str, str]:
    """Add the copy's interpreter and remove every route to the real repository's git."""
    env = dict(env)
    configure_python_env(env)
    env["PYTHONPATH"] = str(workspace.root)
    env.pop("PYTHONHOME", None)
    for key in (
        "GITHUB_TOKEN",
        "GH_TOKEN",
        "GIT_ASKPASS",
        "SSH_AUTH_SOCK",
        "SSH_AGENT_PID",
        "GIT_DIR",
        "GIT_WORK_TREE",
    ):
        env.pop(key, None)
    env["GIT_CEILING_DIRECTORIES"] = str(workspace.home)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


def context_from_models(payload: dict[str, Any], model: str) -> int | None:
    """Read the context a server reports, from the shapes llama.cpp and Strata use."""
    entries = [entry for entry in payload.get("data") or [] if isinstance(entry, dict)]
    chosen = next((entry for entry in entries if entry.get("id") == model), entries[0] if entries else {})
    sources = (chosen, chosen.get("meta") if isinstance(chosen.get("meta"), dict) else {})
    for source in sources:
        for key in ("context_window", "context_length", "max_model_len", "n_ctx"):
            value = source.get(key) if isinstance(source, dict) else None
            if isinstance(value, (int, float)) and value > 0:
                return int(value)
            if isinstance(value, str) and value.isdigit() and int(value) > 0:
                return int(value)
    return None


def _served_context(base_url: str, model: str, api_key: str) -> int | None:
    """Ask the endpoint what context it serves. None when it does not say."""
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        response = requests.get(f"{base_url.rstrip('/')}/models", headers=headers, timeout=10)
        response.raise_for_status()
        return context_from_models(response.json(), model)
    except (requests.RequestException, ValueError) as error:
        print(f"[WARN] endpoint context unavailable: {error}", flush=True)
        return None


def add_agent_arguments(parser: argparse.ArgumentParser, context_type) -> None:
    """The run arguments every exercise CLI shares. `context_type` is the caller's floor parser."""
    parser.add_argument("--base-url", help="OpenAI-compatible endpoint, for example http://127.0.0.1:8091/v1")
    parser.add_argument("--model", help="Model id the endpoint serves")
    parser.add_argument("--engine", help="Engine name for the evidence ladder, for example llama.cpp")
    parser.add_argument("--api-key", default="noop")
    parser.add_argument("--timeout", type=float, default=900, help="Agent seconds before the process tree is stopped")
    parser.add_argument(
        "--context-window",
        type=context_type,
        default=contexts.REPO_WORK,
        help=f"Model context; {contexts.REPO_WORK} is the whole-repo floor",
    )
    parser.add_argument("--max-tokens", type=int, default=8192)
    parser.add_argument(
        "--prepare-only", action="store_true", help="Build and prove the starting state, then keep the copy"
    )
    parser.add_argument("--keep-sandbox", action="store_true", help="Keep the copy after grading for inspection")
    parser.add_argument("--allow-dirty", action="store_true", help="Snapshot a dirty checkout while developing")


def validate_agent_run(parser: argparse.ArgumentParser, args: argparse.Namespace, label: str) -> None:
    """Refuse a missing endpoint before preparation, and ask consent before a model run."""
    if not args.prepare_only and (not args.base_url or not args.model):
        parser.error("--base-url and --model are required unless --prepare-only or --list is used")
    if not args.prepare_only and not consent.ask(label, args.timeout, args.yes):
        raise SystemExit(1)


def finish_workspace(workspace: Workspace | None, output: RunPaths, keep: bool) -> None:
    """End one run: keep the copy when asked, delete it otherwise, and name the output either way."""
    if workspace is not None:
        if keep:
            print(f"[KEPT] {workspace.root}", flush=True)
        else:
            workspace.remove()
    print(f"[OUTPUT] {output.root}", flush=True)


def context_floor(value: str, floor: int, label: str) -> int:
    """Parse a context size, refusing anything below the caller's floor."""
    size = int(value)
    if size < floor:
        raise argparse.ArgumentTypeError(f"{label} needs at least {floor} context")
    return size


def run_agent(
    workspace: Workspace,
    output: RunPaths,
    label: str,
    base_url: str,
    model: str,
    api_key: str = "noop",
    timeout: float = 900,
    context_window: int = contexts.REPO_WORK,
    max_tokens: int = 8192,
    min_context: int = contexts.REPO_WORK,
) -> dict[str, Any]:
    """Run Pi until it stops or the clock expires. The copy is the only writable checkout.

    the agent is a whole process with no observable startup/load/inference boundary, which is the
      case the shared cold-process contract exists for. It keeps one timing owner and still reports
      elapsed seconds per case
    """
    state_dir = workspace.home / "agent-state"
    served = _served_context(base_url, model, api_key)
    if served is not None and served < min_context:
        raise RuntimeError(f"server reports {served} context; {label} needs at least {min_context}")
    effective = min(context_window, served) if served is not None else context_window
    if served is None:
        print(f"[WARN] endpoint did not report context; keep it at {min_context} or more", flush=True)
    print(f"[INFO] context: {effective}", flush=True)
    endpoint = BenchmarkEndpoint(label, model, base_url, api_key, context_window=effective, max_tokens=max_tokens)
    cmd, env = client_command("pi", llamacpp.LlamaConfig(), endpoint=endpoint, state_dir=state_dir)
    for extension in coding_clients.PI_CLIENT.extensions:
        target = workspace.home / extension.name
        shutil.copy2(extension, target)
        cmd.extend(["--extension", str(target)])
    cmd.extend(["--extension", str(_write_guard(workspace.home))])
    cmd.append(workspace.prompt())
    log_path = output.logs / "agent.log"

    def run() -> tuple[int, bool]:
        """Start Pi, wait for it, and stop its tree. This is the one measured interval."""
        timed_out = False
        with log_path.open("wb") as log:
            process = subprocess.Popen(
                cmd,
                cwd=workspace.root,
                env=_agent_environment(workspace, env),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            try:
                code = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                launch_util.kill_process_tree(process.pid)
                code = process.wait(timeout=10)
            finally:
                if process.poll() is None:
                    launch_util.kill_process_tree(process.pid)
                    process.wait(timeout=10)
        return code, timed_out

    (returncode, timed_out), timing = measure_cold_process(run)
    return {
        "seconds": round(float(timing["process_seconds"]), 1),
        "timing_scope": timing["timing_scope"],
        "returncode": returncode,
        "timed_out": timed_out,
        "context_window": effective,
        "log": str(log_path),
    }


def _parse_junit(path: Path) -> dict[str, int]:
    """Test counts from one pytest junit report: run, passed, failed, errors, skipped.

    Suite attributes only, read as data: the report is our own pytest output, and counting its
    suite tags needs no XML parser.
    """
    text = path.read_text(encoding="utf-8", errors="replace")
    totals = {"run": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    for tag in re.findall(r"<testsuite\b[^>]*>", text):
        counts = {key: int(value) for key, value in re.findall(r'(\w+)="(\d+)"', tag)}
        run = counts.get("tests", 0)
        totals["run"] += run
        totals["failed"] += counts.get("failures", 0)
        totals["errors"] += counts.get("errors", 0)
        totals["skipped"] += counts.get("skipped", 0)
        totals["passed"] += run - counts.get("failures", 0) - counts.get("errors", 0) - counts.get("skipped", 0)
    return totals


def grade_check(
    workspace: Workspace,
    before: dict[str, str],
    output: RunPaths,
    check_script: str | None = None,
    restore: dict[str, str] | None = None,
    test_paths: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Grade the finished copy: preserve the diff, restore hidden files, then run check and tests.

    restored files arrive after the diff is taken, so
    restoring a test file is not an agent edit
    """
    changes = changed_paths(before, tree_manifest(workspace.root))
    changed_dir = output.artifacts / "changed"
    for relative in changes["added"] + changes["modified"]:
        source = workspace.root / relative
        if source.is_file() and source.stat().st_size <= 1024 * 1024:
            target = changed_dir / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    result: dict[str, Any] = {"changes": changes}
    for relative, content in (restore or {}).items():
        target = workspace.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    if check_script is not None:
        ran = run_python(workspace.root, check_script, timeout=120)
        log = ran.stdout + ran.stderr
        (output.artifacts / "check.log").write_text(log, encoding="utf-8", newline="\n")
        result["check_passed"] = ran.returncode == 0
        result["check"] = log.strip().splitlines()[-1] if log.strip() else ""
    if test_paths:
        junit = output.artifacts / "tests.xml"
        ran = run_command(
            workspace.root,
            [str(VENV_PYTHON), "-m", "pytest", *test_paths, "-q", "-p", "no:cacheprovider", f"--junitxml={junit}"],
            timeout=600,
        )
        (output.artifacts / "tests.log").write_text(ran.stdout + ran.stderr, encoding="utf-8", newline="\n")
        result["tests"] = (
            _parse_junit(junit) if junit.is_file() else {"run": 0, "passed": 0, "failed": 0, "errors": 1, "skipped": 0}
        )
        result["tests_passed"] = (
            result["tests"]["failed"] == 0 and result["tests"]["errors"] == 0 and result["tests"]["run"] > 0
        )
    return result


def write_summary(output: RunPaths, row: dict[str, Any], commit: str) -> None:
    """Persist one run row with its source commit as the run's summary evidence."""
    (output.artifacts / "summary.json").write_text(
        json.dumps({**row, "commit": commit}, indent=2) + "\n", encoding="utf-8"
    )


def hidden_test_content(relative: str) -> str:
    """A tracked test file's text from the real checkout, for restoring it at grade time."""
    return (project_cfg.BASE_DIR / relative).read_text(encoding="utf-8")
