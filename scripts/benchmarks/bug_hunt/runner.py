"""Run one local model against one injected defect, then delete the checkout."""

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import requests

from scripts.benchmarks.bug_hunt.bugs import BUGS
from scripts.benchmarks.bug_hunt.sandbox import Sandbox, changed_paths, prepare_sandbox, run_python, tree_manifest
from scripts.benchmarks.coding_agents.shared.benchmark_agents import client_command
from scripts.benchmarks.coding_agents.shared.benchmark_backends import BenchmarkEndpoint
from scripts.benchmarks.shared.benchmark import measure_cold_process
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.benchmarks.shared.reporting import report_run
from scripts.config.shared import contexts
from scripts.launchers import launch_util
from scripts.launchers import launcher_config as cfg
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


def write_guard(home: Path) -> Path:
    """The Pi policy file lives beside the sandbox, never inside it."""
    path = home / "sandbox-guard.ts"
    path.write_text(GUARD, encoding="utf-8", newline="\n")
    return path


def agent_environment(sandbox: Sandbox, env: dict[str, str]) -> dict[str, str]:
    """Add the copy's interpreter and remove every route to the real repository's git."""
    env = dict(env)
    env["PATH"] = str(cfg.VENV_PYTHON.parent) + os.pathsep + env.get("PATH", "")
    env["VIRTUAL_ENV"] = str(cfg.VENV_PYTHON.parent.parent)
    env["PYTHONPATH"] = str(sandbox.root)
    env["PYTHONIOENCODING"] = "utf-8"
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
    env["GIT_CEILING_DIRECTORIES"] = str(sandbox.home)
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


def served_context(base_url: str, model: str, api_key: str) -> int | None:
    """Ask the endpoint what context it serves. None when it does not say."""
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        response = requests.get(f"{base_url.rstrip('/')}/models", headers=headers, timeout=10)
        response.raise_for_status()
        return context_from_models(response.json(), model)
    except (requests.RequestException, ValueError) as error:
        print(f"[WARN] endpoint context unavailable: {error}", flush=True)
        return None


def run_agent(sandbox: Sandbox, args: argparse.Namespace, output: RunPaths) -> dict[str, Any]:
    """Run Pi until it stops or the clock expires. The copy is the only writable checkout."""
    state_dir = sandbox.home / "agent-state"
    served = served_context(args.base_url, args.model, args.api_key)
    if served is not None and served < contexts.REPO_WORK:
        raise RuntimeError(f"server reports {served} context; bug hunt needs at least {contexts.REPO_WORK}")
    context_window = min(args.context_window, served) if served is not None else args.context_window
    if served is None:
        print(f"[WARN] endpoint did not report context; keep it at {contexts.REPO_WORK} or more", flush=True)
    print(f"[INFO] context: {context_window}", flush=True)
    endpoint = BenchmarkEndpoint(
        "bug_hunt", args.model, args.base_url, args.api_key, context_window=context_window, max_tokens=args.max_tokens
    )
    cmd, env = client_command("pi", llamacpp.LlamaConfig(), endpoint=endpoint, state_dir=state_dir)
    for extension in cfg.PI_CLIENT.extensions:
        target = sandbox.home / extension.name
        shutil.copy2(extension, target)
        cmd.extend(["--extension", str(target)])
    cmd.extend(["--extension", str(write_guard(sandbox.home))])
    cmd.append(sandbox.prompt())
    log_path = output.logs / "agent.log"

    def run_agent() -> tuple[int, bool]:
        """Start Pi, wait for it, and stop its tree. This is the one measured interval."""
        timed_out = False
        with log_path.open("wb") as log:
            process = subprocess.Popen(
                cmd,
                cwd=sandbox.root,
                env=agent_environment(sandbox, env),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            try:
                code = process.wait(timeout=args.timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                launch_util.kill_process_tree(process.pid)
                code = process.wait(timeout=10)
            finally:
                if process.poll() is None:
                    launch_util.kill_process_tree(process.pid)
                    process.wait(timeout=10)
        return code, timed_out

    # - the agent is a whole process with no observable startup/load/inference boundary, which is the
    #   case the shared cold-process contract exists for. It keeps one timing owner and still reports
    #   elapsed seconds per case
    (returncode, timed_out), timing = measure_cold_process(run_agent)
    return {
        "seconds": round(float(timing["process_seconds"]), 1),
        "timing_scope": timing["timing_scope"],
        "returncode": returncode,
        "timed_out": timed_out,
        "context_window": context_window,
        "log": str(log_path),
    }


def grade(sandbox: Sandbox, before: dict[str, str], output: RunPaths) -> dict[str, Any]:
    """Run the hidden check and preserve the agent's diff as evidence."""
    result = run_python(sandbox.root, sandbox.bug.check, timeout=120)
    check_log = result.stdout + result.stderr
    (output.artifacts / "check.log").write_text(check_log, encoding="utf-8", newline="\n")
    changes = changed_paths(before, tree_manifest(sandbox.root))
    changed_dir = output.artifacts / "changed"
    for relative in changes["added"] + changes["modified"]:
        source = sandbox.root / relative
        if source.is_file() and source.stat().st_size <= 1024 * 1024:
            target = changed_dir / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    return {
        "fixed": result.returncode == 0,
        "check": check_log.strip().splitlines()[-1] if check_log.strip() else "",
        "changes": changes,
    }


def repo_context(value: str) -> int:
    """Parse a context size, refusing anything below the whole-repo floor."""
    size = int(value)
    if size < contexts.REPO_WORK:
        raise argparse.ArgumentTypeError(f"bug hunt needs at least {contexts.REPO_WORK} context")
    return size


def build_parser() -> argparse.ArgumentParser:
    """The command line, including the context floor bug hunt needs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bug", choices=sorted(BUGS), default="staleness-large")
    parser.add_argument("--base-url", help="OpenAI-compatible endpoint, for example http://127.0.0.1:8091/v1")
    parser.add_argument("--model", help="Model id the endpoint serves")
    parser.add_argument("--api-key", default="noop")
    parser.add_argument("--timeout", type=float, default=900, help="Agent seconds before the process tree is stopped")
    parser.add_argument(
        "--context-window",
        type=repo_context,
        default=contexts.REPO_WORK,
        help=f"Model context; {contexts.REPO_WORK} is the whole-repo floor",
    )
    parser.add_argument("--max-tokens", type=int, default=8192)
    parser.add_argument("--prepare-only", action="store_true", help="Build and reproduce, then keep the copy")
    parser.add_argument("--keep-sandbox", action="store_true", help="Keep the copy after grading for inspection")
    parser.add_argument("--allow-dirty", action="store_true", help="Snapshot a dirty checkout while developing")
    parser.add_argument("--list", action="store_true", help="List the available bugs")
    consent.flag(parser)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.list:
        for name, bug in sorted(BUGS.items()):
            print(f"{name}: {bug.summary}")
        return
    if not args.prepare_only and (not args.base_url or not args.model):
        parser.error("--base-url and --model are required unless --prepare-only or --list is used")
    if not args.prepare_only and not consent.ask("Bug hunt", args.timeout, args.yes):
        raise SystemExit(1)

    output = BenchmarkPaths(__file__).new_run()
    bug = BUGS[args.bug]
    sandbox: Sandbox | None = None
    try:
        with report_run(
            output,
            f"bug_hunt/{bug.name}",
            "bug_hunt",
            settings={
                "bug": bug.name,
                "model": args.model,
                "base_url": args.base_url,
                "timeout_seconds": args.timeout,
                "context_window": args.context_window,
            },
        ) as report:
            sandbox = prepare_sandbox(bug, require_clean=not args.allow_dirty)
            (output.artifacts / "error.txt").write_text(sandbox.error + "\n", encoding="utf-8", newline="\n")
            (output.artifacts / "prompt.txt").write_text(sandbox.prompt(), encoding="utf-8", newline="\n")
            (output.artifacts / "repro.log").write_text(sandbox.repro_log, encoding="utf-8", newline="\n")
            print(f"[OK] {bug.name} reproduced: {sandbox.error}", flush=True)
            print(f"[INFO] sandbox: {sandbox.root}", flush=True)
            if args.prepare_only:
                report.status = "completed"
                return
            before = tree_manifest(sandbox.root)
            run = run_agent(sandbox, args, output)
            graded = grade(sandbox, before, output)
            row = {"bug": bug.name, "model": args.model, **run, **graded}
            report.results.append(row)
            (output.artifacts / "summary.json").write_text(
                json.dumps({**row, "commit": sandbox.commit}, indent=2) + "\n", encoding="utf-8"
            )
            print(
                f"[{'OK' if graded['fixed'] else 'FAIL'}] fixed={graded['fixed']} timed_out={run['timed_out']}",
                flush=True,
            )
    finally:
        if sandbox is not None:
            if args.keep_sandbox or args.prepare_only:
                print(f"[KEPT] {sandbox.root}", flush=True)
            else:
                sandbox.remove()
        print(f"[OUTPUT] {output.root}", flush=True)


if __name__ == "__main__":
    main()
