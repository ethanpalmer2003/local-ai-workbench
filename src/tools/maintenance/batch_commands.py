"""Single owner for generated batch and shell wrappers.

Routine entry points come from BATCH_COMMANDS. special OS entry points stay hand-written.
Usage: `python -m src.tools.maintenance.batch_commands --write`
"""

import posixpath
from dataclasses import dataclass
from pathlib import Path

from src.config import project_config as project_cfg
from src.shared.cli import flag_parser
from src.shared.tables import render_table


@dataclass(frozen=True)
class BatchCommand:
    """One routine command rendered into Windows and Linux wrappers."""

    path: str
    title: str
    module: str
    args: tuple[str, ...] = ()
    purpose: tuple[str, ...] = ()
    no_pause: bool = False
    platforms: str = "both"

    @property
    def tree(self) -> str:
        """The entry-point tree: main launchers in bin, helper wrappers in scripts."""
        return "bin" if self.path.startswith(("browser/launch_", "launch_")) else "scripts"


BATCH_COMMANDS: tuple[BatchCommand, ...] = (
    BatchCommand(
        path="benchmarks/benchmark_asr_compare",
        title="ASR Comparison",
        module="src.benchmarks.speech.asr.asr_resident_compare",
    ),
    BatchCommand(
        path="benchmarks/benchmark_coding_agent",
        title="Coding Agent Benchmarks",
        module="src.benchmarks.coding_agent.shared.benchmark_agents",
        args=("--suite", "polyglot", "--tasks", "proverb", "--repeats", "1"),
        purpose=("- No arguments runs the quick check: one task, one repeat. Pass arguments for a wider matrix.",),
    ),
    BatchCommand(
        path="benchmarks/benchmark_framework_compare",
        title="Language practice comparison",
        module="src.benchmarks.language.framework_compare",
        purpose=(
            "Practice stack vs Lemonade vs KoboldCpp: chat, Kokoro speech and recognition, one stack at a time.",
            "Reports land in the benchmark output tree. The module covers the log, so nothing is teed here.",
        ),
    ),
    BatchCommand(
        path="benchmarks/retest_broken_llm_engines",
        title="Retest broken LLM engines",
        module="src.benchmarks.inference_engines.retest_llm_engines",
        args=("--set", "broken"),
        purpose=("Broken LLM engines only: Loom and HRX. The default retest. A pass means one now works.",),
    ),
    BatchCommand(
        path="benchmarks/retest_working_llm_engines",
        title="Retest working LLM engines",
        module="src.benchmarks.inference_engines.retest_llm_engines",
        args=("--set", "working"),
        purpose=("Working LLM engines: a short arm for llama.cpp, Strata and the Lemonade/Kobold stacks.",),
    ),
    BatchCommand(path="browser/launch_kobold", title="KoboldCpp Launcher", module="src.launchers.koboldcpp.kobold"),
    BatchCommand(
        path="browser/launch_kobold_no_model",
        title="KoboldCpp chat (no model, llama.cpp)",
        module="src.launchers.koboldcpp.kobold",
        args=("--llm", "external", "--usage-profile", "shared"),
    ),
    BatchCommand(
        path="browser/launch_language_kobold",
        title="KoboldCpp Language Practice",
        module="src.launchers.koboldcpp.kobold",
        args=("--usage-profile", "shared", "--speech-engine", "audiocpp", "--practice-ui"),
    ),
    BatchCommand(
        path="browser/launch_language_kobold_no_model",
        title="KoboldCpp Language Practice (no model, llama.cpp)",
        module="src.launchers.koboldcpp.kobold",
        args=("--llm", "external", "--usage-profile", "shared", "--speech-engine", "audiocpp", "--practice-ui"),
    ),
    BatchCommand(
        path="browser/launch_polystrata",
        title="PolyStrata",
        module="src.launchers.polystrata_proxy",
        purpose=("Launch the PolyStrata Qwen4 lazy proxy and backend terminal.",),
    ),
    BatchCommand(
        path="browser/launch_sdcpp", title="SdCpp Browser UI", module="src.launchers.sdcpp.proxy", args=("--open-test",)
    ),
    BatchCommand(
        path="build_frameworks",
        title="Framework Builds",
        module="src.download.frameworks.build_frameworks",
        purpose=(
            "Check or run the hand-built frameworks: Avalon, HRX and the RDNA tree.",
            "Without --build it prints status only. Add --build to compile.",
        ),
    ),
    BatchCommand(
        path="checks/review_code_similarity", title="Code Duplicates", module="src.review.checks.similarity --code"
    ),
    BatchCommand(
        path="checks/review_codecharta",
        title="CodeCharta Map",
        module="src.review.registries.codecharta --write",
        purpose=("Write cc.json for the CodeCharta tree and dependency views.",),
    ),
    BatchCommand(
        path="checks/review_document_similarity", title="Markdown Duplicates", module="src.review.checks.similarity"
    ),
    BatchCommand(path="checks/review_handoff", title="Handoff Bundle", module="src.review.tools.handoff"),
    BatchCommand(
        path="checks/review_jscpd",
        title="Duplicate Blocks (jscpd)",
        module="src.review.registries.jscpd_report",
        purpose=("Duplicate blocks through jscpd. Every duplicated logic block fails.",),
    ),
    BatchCommand(
        path="checks/review_refresh_capability_matrix",
        title="Capability Matrix",
        module="src.tools.reporting.capability_matrix",
        purpose=("Last-run evidence table for the long opt-in checks. Add --check to fail on stale rows.",),
    ),
    BatchCommand(
        path="checks/review_server_args",
        title="Llama Server Args",
        module="src.launchers.llamacpp.server_args",
        purpose=("One llama.cpp profile's effective server command, layer by layer: profile name, optional --build.",),
    ),
    BatchCommand(
        path="checks/test_full",
        title="Full Validation",
        module="src.tests.validate",
        purpose=(
            "Full validation: update frameworks first, then the gate, the model-free suite and both live",
            "suites, in one progress bar. --no-update skips the framework preflight. --force reruns live suites.",
            "A stage that ends above its expected range is reported as slow.",
        ),
    ),
    BatchCommand(
        path="checks/test_live_all",
        title="Live All",
        module="src.tests.run",
        args=("--suite", "all"),
        purpose=(
            "Both native suites: launcher/proxy wiring, then every backend probe.",
            "Refuses if a user session already holds a service port.",
        ),
    ),
    BatchCommand(
        path="checks/test_live_backends",
        title="Live Backends",
        module="src.tests.run",
        args=("--suite", "backends"),
        purpose=(
            "Native backend probes: each engine/model loads and answers. No launcher/proxy wiring.",
            "`--only NAME...` narrows the probe list. Refuses if a user session holds a service port.",
        ),
    ),
    BatchCommand(
        path="checks/test_live_launchers",
        title="Live Launchers",
        module="src.tests.run",
        args=("--suite", "launchers"),
        purpose=(
            "Native launcher/proxy wiring: starts the real launchers, generates output, stops owned processes.",
            "Refuses if a user session already holds a service port.",
        ),
    ),
    BatchCommand(
        path="checks/test_model_free",
        title="Model-Free Tests",
        module="src.tests.run",
        purpose=("Model-free regression suite: no VRAM, no model processes, no port kills.",),
    ),
    BatchCommand(
        path="land",
        title="Land",
        module="src.tools.land",
        purpose=("Land one change: stage, commit through the scoped hooks, and push.", 'Flags: -m "message"'),
    ),
    BatchCommand(
        path="launch_llamacpp_agent",
        title="llama.cpp Coding Agent",
        module="src.launchers.llamacpp.llamacpp_pi",
        purpose=(
            "Thin wrapper - all logic lives in the Python module.",
            "Any override goes through %* below - no need to edit this file.",
            "Examples:",
            "  launch_llamacpp_agent.bat --ini-profile qwen4",
            "  launch_llamacpp_agent.bat --ini-profile glimmer",
            "  launch_llamacpp_agent.bat --ini-set ctx-size=131072",
            "  launch_llamacpp_agent.bat --ini-skip --ini-set ctx-size=131072",
            "- Uses the default coding harness. Pass --client to override.",
        ),
    ),
    BatchCommand(
        path="launch_nonlocal_agent",
        title="Nonlocal Coding Agent",
        module="src.launchers.coding_agent.nonlocal_agent",
        purpose=(
            "Nonlocal harness launcher over the configured provider and model.",
            "Examples:",
            "  launch_nonlocal_agent.bat --harness pi",
            "  launch_nonlocal_agent.bat --harness oppi",
            "  launch_nonlocal_agent.bat --harness codex",
            "  launch_nonlocal_agent.bat --harness freehand",
        ),
    ),
    BatchCommand(
        path="launch_polystrata_agent",
        title="PolyStrata Coding Agent",
        module="src.launchers.coding_local",
        purpose=("Default local coding route.",),
    ),
    BatchCommand(
        path="manage/manage_cleanup_state",
        title="Cleanup State",
        module="src.tools.maintenance.state_cleanup",
        purpose=("- Prunes orphaned temp extractions, aborted downloads and old logs. --dry-run to preview.",),
    ),
    BatchCommand(
        path="manage/manage_kill_ai_services",
        title="Stop C AI Services",
        module="src.launchers.kill_all_services",
        args=("--yes",),
        purpose=(
            "--non-agents keeps coding agents, llama.cpp and Strata running.",
            "--yes because the double-click is the confirmation. Pass --non-agents to spare the agent stack.",
        ),
    ),
    BatchCommand(
        path="manage/manage_low_integrity",
        title="Low Integrity Labels",
        module="src.review.audit.windows.low_integrity",
        platforms="windows",
    ),
    BatchCommand(
        path="manage/manage_rocm_installs",
        title="ROCm Inventory",
        module="src.review.audit.windows.rocm_inventory",
        purpose=(
            "Inventory ROCm installs on this machine: location, kind, version, size and project references.",
            "Read-only. --json prints machine-readable rows, --no-sizes skips walking each tree.",
        ),
    ),
    BatchCommand(
        path="manage/manage_strata_profile",
        title="Strata Profile Links",
        module="src.review.audit.windows.strata_profile",
        platforms="windows",
    ),
    BatchCommand(
        path="models/analyze_model_metadata", title="Model Metadata", module="src.download.models.analyze_model"
    ),
    BatchCommand(
        path="models/check_installed_models", title="Model sync check", module="src.download.models.model_sync"
    ),
    BatchCommand(
        path="models/download_models",
        title="Model Downloads",
        module="src.download.models.download_models",
        purpose=(
            "Download catalog models. With no arguments, fetch missing catalog files.",
            "Never looks for newer versions. Update_models does that. Arbitrary repo/url/file flags pass through.",
        ),
    ),
    BatchCommand(
        path="models/report_model_languages", title="Model Languages", module="src.config.models.model_languages"
    ),
    BatchCommand(
        path="models/update_models",
        title="Model Updates",
        module="src.download.models.update_models",
        purpose=(
            "Install missing catalog models and bring installed ones to their newest release: check versioned",
            "families, download the newer file, rewrite references and move old weights to trash. --dry-run previews.",
        ),
    ),
    BatchCommand(
        path="update_all",
        title="Setup and Updates",
        module="src.download.update_all",
        args=("--yes",),
        purpose=(
            "Master setup and update in one run: Python environment, frameworks, toolchains and host prerequisites,",
            "models, benchmark corpora and source builds. Use --dry-run to preview, --only step... or --long-only.",
        ),
    ),
    BatchCommand(
        path="update_frameworks",
        title="Framework Updates",
        module="src.tools.stage_runner",
        args=("src.download.frameworks.update_frameworks", "--stage-known", "frameworks", "--yes"),
        purpose=(
            "Update frameworks, toolchains and host prerequisites only. Use update_all for setup and the full pass.",
            "Flags: --skip-comfyui, --check-only, --only name-or-group",
            "Runs through the shared progress bar. Every line the updater prints is kept.",
            "Double-clicking this batch is the request, so the ten-minute update starts without its prompt.",
            "a terminal that cannot answer a prompt would otherwise hold the stage until its cap and kill it.",
        ),
    ),
    BatchCommand(
        path="manage/manage_workbench_autostart",
        title="Workbench Autostart",
        module="src.tools.maintenance.workbench_autostart",
        purpose=(
            "Register the always-on workbench at logon. It loads no model and starts no service by itself.",
            "Linux writes the systemd user unit. Windows registers the logon task.",
        ),
    ),
    BatchCommand(
        path="manage/manage_workbench_autostart_off",
        title="Workbench Autostart Off",
        module="src.tools.maintenance.workbench_autostart",
        args=("--off",),
        purpose=("Remove the logon autostart registered by manage_workbench_autostart.",),
    ),
    BatchCommand(
        path="browser/launch_workbench",
        title="AI Workbench",
        module="src.launchers.workbench.launch",
        no_pause=True,
        purpose=(
            "Start the workbench on every interface in the configured launch mode: console or headless.",
            "Headless starts go through the launch registry and write the autostart log under the temporary runs tree.",
        ),
    ),
    BatchCommand(path="checks/check_repo", title="Repository Review", module="src.review", args=("--all", "--push")),
    BatchCommand(path="checks/format_py", title="Python Format", module="src.review.tools.format_py"),
    BatchCommand(
        path="models/sync_python_env",
        title="Sync Python Environment",
        module="src.tools.maintenance.sync_python_env",
        purpose=("Create or sync .venv from uv.lock, install hooks and report whether the environment matches.",),
    ),
)

SPECIAL_BATCHES: frozenset[tuple[str, str]] = frozenset(
    {("bin", "browser/comfyui/launch_comfyui"), ("scripts", "browser/comfyui/comfyui_bootstrap")}
)
WINDOWS_ONLY_BATCHES: frozenset[tuple[str, str]] = SPECIAL_BATCHES | frozenset(
    (command.tree, command.path) for command in BATCH_COMMANDS if command.platforms == "windows"
)
LINUX_ONLY_BATCHES: frozenset[tuple[str, str]] = frozenset(
    (command.tree, command.path) for command in BATCH_COMMANDS if command.platforms == "linux"
)


def _runner_relative(command: BatchCommand, os_name: str, suffix: str) -> str:
    parent = Path(command.path).parent.as_posix()
    start = f"{command.tree}/{os_name}" if parent == "." else f"{command.tree}/{os_name}/{parent}"
    return posixpath.relpath(f"scripts/{os_name}/_run{suffix}", start=start)


def _render_windows(command: BatchCommand) -> str:
    """Render the Windows batch wrapper for one manifest command."""
    runner = f"%~dp0{_runner_relative(command, 'windows', '.bat')}"
    args = " ".join(command.args)
    call_args = f"{args} %*" if args else "%*"
    lines = ["@echo off"]
    lines.extend(f"rem {line}" for line in command.purpose)
    if command.no_pause:
        lines.append('set "RUN_NO_PAUSE=1"')
    lines.extend(
        [
            f'set "RUN_TITLE={command.title}"',
            f'set "RUN_MODULE={command.module}"',
            f'call "{runner}" {call_args}',
            "exit /b %ERRORLEVEL%",
        ]
    )
    return "\n".join(lines) + "\n"


def _render_linux(command: BatchCommand) -> str:
    """Render the POSIX shell mirror for one manifest command."""
    runner = f'$(dirname "$0")/{_runner_relative(command, "linux", ".sh")}'
    args = " ".join(command.args)
    call_args = f'{args} "$@"' if args else '"$@"'
    lines = [
        "#!/bin/sh",
        "# Generated from the batch manifest. Edit the manifest instead.",
        f'RUN_TITLE="{command.title}"',
        f'RUN_MODULE="{command.module}"',
        "export RUN_TITLE RUN_MODULE",
        f'exec "{runner}" {call_args}',
    ]
    return "\n".join(lines) + "\n"


def _wrapper_paths(command: BatchCommand, root: Path | None = None) -> tuple[Path, Path]:
    """The Windows and Linux paths for one manifest command."""
    base = project_cfg.BASE_DIR if root is None else root
    relative = Path(command.path)
    return (
        base / command.tree / "windows" / relative.with_suffix(".bat"),
        base / command.tree / "linux" / relative.with_suffix(".sh"),
    )


def _wrapper_allowed(command: BatchCommand, path: Path) -> bool:
    """Whether this platform runs the command at all."""
    if command.platforms == "both":
        return True
    return (command.platforms == "windows") == (path.suffix == ".bat")


def _wrapper_issues(base: Path, command: BatchCommand) -> list[str]:
    windows, linux = _wrapper_paths(command, base)
    issues: list[str] = []
    for path, expected in ((windows, _render_windows(command)), (linux, _render_linux(command))):
        relative = path.relative_to(base).as_posix()
        if not _wrapper_allowed(command, path):
            if path.is_file():
                issues.append(f"Wrapper for another platform: {relative}")
            continue
        if not path.is_file():
            issues.append(f"Missing generated wrapper: {relative}")
        elif path.read_text(encoding="utf-8") != expected:
            issues.append(f"Generated wrapper is stale: {relative}")
    return issues


def _unlisted_issues(base: Path, folder: str, suffix: str) -> list[str]:
    listed = {(command.tree, command.path) for command in BATCH_COMMANDS}
    issues: list[str] = []
    for tree in project_cfg.BATCH_DIRS:
        root = tree / folder
        if not root.is_dir():
            continue
        for path in sorted(root.rglob(f"*{suffix}")):
            if path.name.startswith("_"):
                continue
            relative = path.relative_to(root).with_suffix("").as_posix()
            if (tree.name, relative) not in listed and (tree.name, relative) not in SPECIAL_BATCHES:
                kind = "Batch" if suffix == ".bat" else "Shell wrapper"
                issues.append(f"{kind} is not in the manifest: {path.relative_to(base).as_posix()}")
    return issues


def _manifest_issues(root: Path | None = None) -> list[str]:
    """Report wrapper drift and routine wrappers missing from the manifest."""
    base = project_cfg.BASE_DIR if root is None else root
    issues = [issue for command in BATCH_COMMANDS for issue in _wrapper_issues(base, command)]
    return issues + _unlisted_issues(base, "windows", ".bat") + _unlisted_issues(base, "linux", ".sh")


def _write_wrappers(root: Path | None = None) -> list[Path]:
    """Write every generated wrapper and return the paths."""
    base = project_cfg.BASE_DIR if root is None else root
    written: list[Path] = []
    for command in BATCH_COMMANDS:
        windows, linux = _wrapper_paths(command, base)
        for path, text in ((windows, _render_windows(command)), (linux, _render_linux(command))):
            if not _wrapper_allowed(command, path):
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = text.replace("\n", "\r\n") if path.suffix == ".bat" else text
            path.write_bytes(payload.encode("utf-8"))
            if path.suffix == ".sh":
                path.chmod(path.stat().st_mode | 0o111)
            written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    """Report wrapper drift, or rewrite every wrapper with --write."""
    parser = flag_parser(__doc__, "--write", "write generated batch wrappers")
    args = parser.parse_args(argv)
    if args.write:
        written = _write_wrappers()
        print(f"[INFO] wrote {len(written)} generated batch wrappers")
        return 0
    issues = _manifest_issues()
    if issues:
        print(render_table([[issue] for issue in issues], ("issue",)))
    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
