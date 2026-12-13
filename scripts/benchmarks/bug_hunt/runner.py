"""Run one local model against one injected defect, then delete the checkout."""

import argparse
from typing import Any

from scripts.benchmarks.bug_hunt.bugs import BUGS
from scripts.benchmarks.bug_hunt.sandbox import Sandbox, prepare_sandbox, tree_manifest
from scripts.benchmarks.exercise.runner import (
    add_agent_arguments,
    context_floor,
    context_from_models,
    finish_workspace,
    grade_check,
    run_agent,
    write_summary,
)
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.benchmarks.shared.reporting import report_run
from scripts.config.shared import contexts
from scripts.shared import consent
from scripts.shared.tables import render_table

__all__ = ["build_parser", "context_from_models", "grade", "repo_context", "run_agent"]


def grade(sandbox: Sandbox, before: dict[str, str], output: RunPaths) -> dict[str, Any]:
    """Run the hidden check and preserve the agent's diff as evidence."""
    graded = grade_check(sandbox.workspace, before, output, check_script=sandbox.bug.check)
    return {"fixed": graded["check_passed"], "check": graded["check"], "changes": graded["changes"]}


def repo_context(value: str) -> int:
    """Parse a context size, refusing anything below the whole-repo floor."""
    return context_floor(value, contexts.REPO_WORK, "bug hunt")


def build_parser() -> argparse.ArgumentParser:
    """The command line, including the context floor bug hunt needs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bug", choices=sorted(BUGS), default="staleness-large")
    add_agent_arguments(parser, repo_context)
    parser.add_argument("--list", action="store_true", help="List the available bugs")
    consent.flag(parser)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.list:
        print(render_table([[name, bug.summary] for name, bug in sorted(BUGS.items())], ("bug", "summary")))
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
            run = run_agent(
                sandbox.workspace,
                output,
                label="bug hunt",
                base_url=args.base_url,
                model=args.model,
                api_key=args.api_key,
                timeout=args.timeout,
                context_window=args.context_window,
                max_tokens=args.max_tokens,
            )
            graded = grade(sandbox, before, output)
            row = {"bug": bug.name, "model": args.model, **run, **graded}
            report.results.append(row)
            write_summary(output, row, sandbox.commit)
            print(
                f"[{'OK' if graded['fixed'] else 'FAIL'}] fixed={graded['fixed']} timed_out={run['timed_out']}",
                flush=True,
            )
    finally:
        finish_workspace(
            sandbox.workspace if sandbox is not None else None, output, keep=args.keep_sandbox or args.prepare_only
        )


if __name__ == "__main__":
    main()
