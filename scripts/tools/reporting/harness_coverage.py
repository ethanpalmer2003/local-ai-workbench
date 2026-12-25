"""Generate the harness-by-policy matrix from adapter imports and host capabilities.

The active target is the harnesses this checkout runs, not something the adapter files can
tell. Command Code and dsh stay kept while the active harnesses carry the current blockers.
A policy counts as covered only when the adapter reaches it and the host exposes every
branch that policy needs. status is a fact about this host and the adapter, not something a
source read can prove.
"""

import argparse
import re

from scripts.config import project_config as project_cfg
from scripts.shared import generated_page

BASE_DIR = project_cfg.BASE_DIR
HARNESS_DIR = BASE_DIR / "harness"
POLICY_DIR = HARNESS_DIR / "policies"
PAGE = HARNESS_DIR / "COVERAGE.md"
ACTIVE = "OpenCode, Pi, Oppi, Goose, Codex and FreeHand"
CAPABILITIES = ("shell", "file_tools", "search", "prompt", "after_tool", "turn", "context", "index_visibility")
ALL_CAPABILITIES = frozenset(CAPABILITIES)
SUPPORT_MODULES = frozenset({"refusal_chain", "shell_command", "tool_vocabulary", "workspace"})
POLICY_BRANCHES: dict[str, tuple[frozenset[str], ...]] = {
    "commit_chain": (frozenset({"shell"}),),
    "deep_scan": (frozenset({"shell"}), frozenset({"search"})),
    "delete_guard": (frozenset({"shell"}), frozenset({"file_tools"})),
    "destructive_git": (frozenset({"shell"}),),
    "full_runs": (frozenset({"shell"}), frozenset({"file_tools"})),
    "inline_python": (frozenset({"shell"}),),
    "job_wait": (frozenset({"shell"}),),
    "launcher_scripts": (frozenset({"shell"}), frozenset({"file_tools"})),
    "model_ops": (frozenset({"shell"}), frozenset({"file_tools"})),
    "output_pipes": (frozenset({"shell"}),),
    "probe_scripts": (frozenset({"shell"}), frozenset({"file_tools"})),
    "response_check": (frozenset({"prompt", "context"}),),
    "retrieval_gate": (frozenset({"prompt", "after_tool", "turn", "index_visibility"}),),
    "review_gate": (frozenset({"shell"}),),
    "third_party_write": (frozenset({"file_tools"}),),
}
HARNESSES: dict[str, tuple[str, list[str], frozenset[str]]] = {
    "OpenCode": ("active", ["harness/opencode/guards/index.js"], ALL_CAPABILITIES),
    "Pi": (
        "active",
        ["scripts/config/coding_agent/pi/extensions/project-guards.ts", "harness/guards/host_guard.js"],
        ALL_CAPABILITIES,
    ),
    "Oppi": (
        "active",
        ["scripts/config/coding_agent/pi/extensions/project-guards.ts", "harness/guards/host_guard.js"],
        ALL_CAPABILITIES,
    ),
    "Goose": (
        "active",
        ["harness/guards/event_guard.mjs", "harness/guards/host_guard.js"],
        ALL_CAPABILITIES - {"context"},
    ),
    "Codex": (
        "active",
        ["harness/guards/event_guard.mjs", "harness/guards/host_guard.js"],
        ALL_CAPABILITIES - {"search"},
    ),
    "FreeHand": ("partial", ["harness/guards/freehand_guard.mjs"], frozenset({"shell"})),
    "Command Code": ("wired", ["harness/commandcode/guards/index.js"], ALL_CAPABILITIES - {"context"}),
    "dsh": (
        "partial",
        ["harness/guard-deep-scan/index.js", "harness/auto-rag/index.js", "harness/guard-launcher-scripts/index.js"],
        ALL_CAPABILITIES - {"context"},
    ),
}
IMPORT = re.compile(r"""(?:from\s+|import\s*\(\s*)['"]([^'"]+)['"]""")


def _policy_names() -> list[str]:
    return sorted(path.stem for path in POLICY_DIR.glob("*.js") if not path.stem.endswith(".test"))


def _imports(adapters: list[str]) -> set[str]:
    """The repository-relative modules each adapter reaches through relative imports."""
    reached: set[str] = set()
    pending = [BASE_DIR / adapter for adapter in adapters]
    root = BASE_DIR.resolve()
    while pending:
        file = pending.pop()
        if not file.is_file() or file.suffix not in {".js", ".mjs", ".ts"}:
            continue
        try:
            relative = file.resolve().relative_to(root).as_posix()
        except ValueError:
            continue
        if relative in reached:
            continue
        reached.add(relative)
        for target in IMPORT.findall(file.read_text(encoding="utf-8")):
            if target.startswith("."):
                pending.append((file.parent / target).resolve())
    return reached


def _status(policy: str, adapters: list[str], capabilities: frozenset[str]) -> str:
    """Whether the imported policy's branches all run on this host's capabilities."""
    if f"harness/policies/{policy}.js" not in _imports(adapters):
        return "no"
    branches = POLICY_BRANCHES[policy]
    wired = sum(branch <= capabilities for branch in branches)
    if wired == len(branches):
        return "yes"
    return "partial" if wired else "no"


def _needs(policy: str) -> str:
    return " & ".join("+".join(sorted(branch)) for branch in POLICY_BRANCHES[policy])


def _render() -> str:
    names = list(HARNESSES)
    capability_rows = [
        f"| {capability} | " + " | ".join("yes" if capability in HARNESSES[name][2] else "no" for name in names) + " |"
        for capability in CAPABILITIES
    ]
    header = " | ".join(f"{name} ({status})" for name, (status, _, _) in HARNESSES.items())
    policy_rows = [
        f"| {policy.replace('_', ' ')} | {_needs(policy)} | "
        + " | ".join(_status(policy, adapters, capabilities) for _, adapters, capabilities in HARNESSES.values())
        + " |"
        for policy in sorted(POLICY_BRANCHES)
    ]
    support = ", ".join(f"`{name}`" for name in sorted(SUPPORT_MODULES))
    lines = [
        "# Harness policy coverage",
        "",
        "Generated by `python -m scripts.tools.reporting.harness_coverage` from adapter imports, host capability "
        "flags and policy branches. Do not edit.",
        "",
        f"Active here: **{ACTIVE}**. Kept from earlier wiring: Command Code and dsh.",
        "A `yes` means the adapter reaches the policy and the host exposes every branch it needs. `partial` means",
        "some branches are wired. `no` means none are. Support modules without a blocker decision",
        f"({support}) are omitted from the policy table.",
        "",
        "## Host capabilities",
        "",
        f"| Capability | {' | '.join(names)} |",
        f"| --- | {' | '.join('---' for _ in names)} |",
        *capability_rows,
        "",
        "## Policy coverage",
        "",
        f"| Policy | Needs | {header} |",
        f"| --- | --- | {' | '.join('---' for _ in names)} |",
        *policy_rows,
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the harness-by-policy matrix.")
    parser.add_argument("--check", action="store_true", help="report whether the committed page is stale")
    args = parser.parse_args(argv)
    return generated_page.publish(PAGE, _render(), args.check, "python -m scripts.tools.reporting.harness_coverage")


if __name__ == "__main__":
    raise SystemExit(main())
