"""Run one local model against one removed feature, then grade tests and a hidden check."""

import argparse
from functools import partial

from scripts.benchmarks.exercise.runner import (
    add_agent_arguments,
    context_floor,
    finish_workspace,
    grade_check,
    hidden_test_content,
    run_agent,
    write_summary,
)
from scripts.benchmarks.exercise.sandbox import tree_manifest
from scripts.benchmarks.feature_impl.cases import CASES, MODES
from scripts.benchmarks.feature_impl.sandbox import prepare_feature
from scripts.benchmarks.shared.paths import BenchmarkPaths
from scripts.benchmarks.shared.reporting import report_run
from scripts.config.shared import contexts
from scripts.shared import consent
from scripts.shared.tables import render_table


def build_parser() -> argparse.ArgumentParser:
    """The command line, including the context floor feature implementation needs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=sorted(CASES), default="speech-rate")
    parser.add_argument(
        "--mode",
        choices=MODES,
        default="code-only",
        help="code-only leaves the feature tests in the copy; tests-removed restores them only for grading",
    )
    add_agent_arguments(parser, partial(context_floor, floor=contexts.REPO_WORK, label="feature implementation"))
    parser.add_argument("--list", action="store_true", help="List the available cases")
    consent.flag(parser)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.list:
        print(render_table([[name, case.summary] for name, case in sorted(CASES.items())], ("case", "summary")))
        return
    if not args.prepare_only and (not args.base_url or not args.model):
        parser.error("--base-url and --model are required unless --prepare-only or --list is used")
    if not args.prepare_only and not consent.ask("Feature implementation", args.timeout, args.yes):
        raise SystemExit(1)

    output = BenchmarkPaths(__file__).new_run()
    case = CASES[args.case]
    workspace = None
    try:
        with report_run(
            output,
            f"feature_impl/{case.name}-{args.mode}",
            "feature_impl",
            settings={
                "case": case.name,
                "mode": args.mode,
                "model": args.model,
                "base_url": args.base_url,
                "timeout_seconds": args.timeout,
                "context_window": args.context_window,
            },
        ) as report:
            workspace = prepare_feature(case, args.mode, require_clean=not args.allow_dirty)
            (output.artifacts / "error.txt").write_text(workspace.error + "\n", encoding="utf-8", newline="\n")
            (output.artifacts / "prompt.txt").write_text(workspace.prompt(), encoding="utf-8", newline="\n")
            (output.artifacts / "probe.log").write_text(workspace.probe_log, encoding="utf-8", newline="\n")
            print(f"[OK] {case.name} ({args.mode}) removed: {workspace.error}", flush=True)
            print(f"[INFO] sandbox: {workspace.root}", flush=True)
            if args.prepare_only:
                report.status = "completed"
                return
            before = tree_manifest(workspace.root)
            run = run_agent(
                workspace,
                output,
                label="feature implementation",
                base_url=args.base_url,
                model=args.model,
                api_key=args.api_key,
                timeout=args.timeout,
                context_window=args.context_window,
                max_tokens=args.max_tokens,
            )
            # tests-removed restores the feature tests only now, after the agent is done, so the
            #   diff evidence above still names only what the agent wrote
            restore = {case.test_path: hidden_test_content(case.test_path)} if args.mode == "tests-removed" else None
            graded = grade_check(
                workspace, before, output, check_script=case.check, restore=restore, test_paths=case.test_paths
            )
            row = {"case": case.name, "mode": args.mode, "model": args.model, **run, **graded}
            report.results.append(row)
            write_summary(output, row, workspace.commit)
            passed = graded["check_passed"] and graded["tests_passed"]
            print(
                f"[{'OK' if passed else 'FAIL'}] check={graded['check_passed']} tests={graded['tests']} "
                f"timed_out={run['timed_out']}",
                flush=True,
            )
    finally:
        finish_workspace(workspace, output, keep=args.keep_sandbox or args.prepare_only)


if __name__ == "__main__":
    main()
