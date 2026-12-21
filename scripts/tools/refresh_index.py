"""Rebuild the code indexes and the QMD embedding index, which nothing else refreshes."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.launchers.launch_util import describe_exit
from scripts.shared import file_sets
from scripts.shared.io import changes
from scripts.shared.platform import api as platform_api

ROLE_NAMES: dict[str, str] = {
    "bat": "Batch entry",
    "harness": "Harness overlay",
    "notes": "Notes",
    project_cfg.repo_relative(project_cfg.TESTS_DIR): "Tests",
    project_cfg.repo_relative(project_cfg.LAUNCHERS_DIR): "Launchers",
    project_cfg.repo_relative(project_cfg.BENCHMARKS_DIR): "Benchmarks",
    project_cfg.repo_relative(project_cfg.CONFIG_DIR): "Configuration",
    project_cfg.repo_relative(project_cfg.DOWNLOAD_DIR): "Downloads",
    project_cfg.repo_relative(project_cfg.REVIEW_DIR): "Repository review",
    project_cfg.repo_relative(project_cfg.SHARED_DIR): "Shared helpers",
    project_cfg.repo_relative(project_cfg.TOOLS_DIR): "Repository tools",
    project_cfg.repo_relative(project_cfg.BENCHMARKS_DIR / "shared"): "Benchmark contract",
    project_cfg.repo_relative(project_cfg.TESTS_DIR / "shared"): "Test helpers",
    "": "Repository root",
}

ROOT_NAMES: dict[str, str] = {
    project_cfg.repo_relative(project_cfg.LAUNCHERS_DIR): "Launcher plumbing",
    project_cfg.repo_relative(project_cfg.BENCHMARKS_DIR): "Benchmark tooling",
    project_cfg.repo_relative(project_cfg.TESTS_DIR): "Test runner",
    project_cfg.repo_relative(project_cfg.REVIEW_DIR): "Review gate",
}

DISPLAY_NAMES: dict[str, str] = {
    "llamacpp": "llama.cpp",
    "koboldcpp": "KoboldCpp",
    "audiocpp": "AudioCpp",
    "sdcpp": "SD.cpp",
    "comfyui": "ComfyUI",
    "lemonade_server": "Lemonade",
    "localai": "LocalAI",
    "strata": "Strata",
    "asr": "ASR",
    "tts": "TTS",
    "embeddings": "Embeddings",
    "shared": "Shared",
    "tools": "Tools",
    "whispercpp": "WhisperCpp",
    "parakeetcpp": "ParakeetCpp",
    "speechcpp": "SpeechCpp",
    "nemo-speechcpp": "NemoSpeechCpp",
    "coding_agent": "Coding agents",
    "deepseek": "DeepSeek",
    "pi": "Pi",
    "littlecoder": "LittleCoder",
    "ohmypi": "OhMyPi",
    "nanocoder": "NanoCoder",
}

DOMINANT_SHARE = 0.6

GRAPHIFY_SUFFIXES = frozenset({".py", ".js", ".cjs", ".mjs", ".ts", ".tsx", ".jsx"})

SHIMS = {
    "codebase-memory-mcp": project_cfg.exe_name("codebase-memory-mcp"),
    "graphify": project_cfg.exe_name("graphify"),
}

LOCK_STALE_SECONDS = 900

COALESCE_SECONDS = 180

CREATE_NEW_PROCESS_GROUP = 0x00000200
Commands = Sequence[Sequence[str]]
Run = Callable[..., Any] | None


@dataclass(frozen=True)
class Step:
    """One inline rebuild: a name for the report, its commands, and why it was skipped."""

    name: str
    commands: tuple[tuple[str, ...], ...] = ()
    skip: str = ""
    cwd: str = ""


@dataclass(frozen=True)
class Plan:
    """What one refresh does: the call graph and QMD now, the architecture graph in the background."""

    memory: Step
    graphify: tuple[tuple[str, ...], ...] = ()
    graphify_skip: str = ""
    qmd: tuple[tuple[str, ...], ...] = ()
    qmd_skip: str = ""


WORKSPACE_INDEXERS = {
    "codebase-memory-mcp": (project_cfg.CODEBASE_MEMORY_PYTHON, "codebase_memory_mcp"),
    "graphify": (project_cfg.GRAPHIFY_PYTHON, "graphify"),
}


def binary(name: str) -> str:
    """The standalone executable for one indexer, when a home shim remains available."""
    shim = Path.home() / ".local" / "bin" / SHIMS[name]
    if shim.is_file():
        return str(shim)
    return shutil.which(name) or ""


def _indexer_prefix(name: str, resolve: Callable[[str], str] | None = None) -> tuple[str, ...]:
    """The command prefix for one indexer: workspace module first, then a resolver or shim."""
    if resolve is not None and resolve is not binary:
        tool = resolve(name)
        return (tool,) if tool else ()
    python, module = WORKSPACE_INDEXERS[name]
    if python.is_file():
        return (str(python), "-m", module)
    tool = binary(name)
    return (tool,) if tool else ()


def needs_graphify(paths: Sequence[str]) -> bool:
    """Whether the commit changed a file graphify extracts. An unknown change set counts as yes."""
    return not paths or any(Path(path).suffix.lower() in GRAPHIFY_SUFFIXES for path in paths)


def graphify_commands(tool: str | Sequence[str], root: Path) -> tuple[tuple[str, ...], ...]:
    """What graphify needs.

    extract, then re-cluster so hubs and communities stay current, then re-export the wiki so the policy's
    broad-navigation entry point matches the new graph.

    The export is last because it reads the graph the first two passes just wrote. It costs about
    a second for ~350 articles.
    """
    prefix = (tool,) if isinstance(tool, str) else tuple(tool)
    graph = project_cfg.GRAPHIFY_OUT_DIR / "graph.json"
    labels = project_cfg.GRAPHIFY_OUT_DIR / ".graphify_labels.json"
    return (
        (*prefix, "update", root.as_posix(), "--no-cluster"),
        (*prefix, "cluster-only", root.as_posix(), "--no-label", "--no-viz"),
        (*prefix, "export", "wiki", "--graph", graph.as_posix(), "--labels", labels.as_posix()),
    )


def memory_commands(tool: str | Sequence[str], root: Path) -> tuple[tuple[str, ...], ...]:
    """What the call graph needs: one repo index in fast mode."""
    prefix = (tool,) if isinstance(tool, str) else tuple(tool)
    return ((*prefix, "--quiet", "cli", "index_repository", "--repo-path", root.as_posix(), "--mode", "fast"),)


def bun_exe() -> str:
    """The real Bun executable, preferring the workspace copy over the user install."""
    workspace = project_cfg.TOOL_BIN_DIR / project_cfg.exe_name("bun")
    if workspace.is_file():
        return str(workspace)
    home = Path.home()
    for candidate in (
        home / "AppData" / "Roaming" / "npm" / "node_modules" / "bun" / "bin" / project_cfg.exe_name("bun"),
        home / ".bun" / "bin" / project_cfg.exe_name("bun"),
    ):
        if candidate.is_file():
            return str(candidate)
    return shutil.which("bun") or ""


def qmd_tool() -> tuple[str, str]:
    """Bun and the QMD entry point. Either is empty when its install is missing."""
    bun = bun_exe()
    for entry in (
        project_cfg.QMD_ENTRY,
        Path.home() / ".bun" / "install" / "global" / "node_modules" / "@tobilu" / "qmd" / "dist" / "cli" / "qmd.js",
    ):
        if entry.is_file():
            return bun, str(entry)
    return bun, ""


def qmd_commands(bun: str, entry: str) -> tuple[tuple[str, ...], ...]:
    """What QMD needs: rescan the collections, then embed the changed chunks."""
    return ((bun, entry, "update"), (bun, entry, "embed"))


def plan(paths: Sequence[str], root: Path, resolve: Callable[[str], str] = binary, force: bool = False) -> Plan:
    """The rebuilds this change set calls for. Force plans everything, for a manual test run."""
    memory = _indexer_prefix("codebase-memory-mcp", resolve)
    if not memory:
        step = Step("codebase-memory", (), "codebase-memory-mcp not installed", root.as_posix())
    elif not force and not needs_graphify(paths):
        step = Step("codebase-memory", (), "no extracted file in this commit", root.as_posix())
    else:
        step = Step("codebase-memory", memory_commands(memory, root), "", root.as_posix())
    bun, entry = qmd_tool()
    indexed = force or not paths or any(Path(path).suffix.lower() in {".md", ".py"} for path in paths)
    qmd = qmd_commands(bun, entry) if bun and entry and indexed else ()
    qmd_skip = ""
    if not qmd:
        qmd_skip = (
            "bun not installed" if not bun else "qmd not installed" if not entry else "no indexed file in this commit"
        )
    tool = _indexer_prefix("graphify", resolve)
    if not tool:
        return Plan(step, (), "graphify not installed", qmd, qmd_skip)
    if not force and not needs_graphify(paths):
        return Plan(step, (), "no extracted file in this commit", qmd, qmd_skip)
    return Plan(step, graphify_commands(tool, root), "", qmd, qmd_skip)


def _command_environment(command: Sequence[str]) -> dict[str, str]:
    """The environment for one indexer command, keeping QMD models under workspace data."""
    environment = {**os.environ, "GRAPHIFY_NO_BACKUP": "1", "QMD_TRUST_LOCAL_CONFIG": "1"}
    if any(Path(part).name == project_cfg.QMD_ENTRY.name for part in command[:3]):
        environment.update(
            {
                "XDG_CACHE_HOME": str(project_cfg.QMD_CACHE_HOME),
                "BUN_INSTALL": str(project_cfg.TOOL_BUN_DIR),
                "BUN_INSTALL_CACHE_DIR": str(project_cfg.TOOL_BUN_CACHE_DIR),
                "BUN_RUNTIME_TRANSPILER_CACHE_PATH": str(project_cfg.TOOL_BUN_TRANSPILER_DIR),
            }
        )
    return environment


def _run_commands(commands: Commands, cwd: str | None, *, run: Run = None) -> tuple[int, str]:
    """Run commands in order, stopping at the first failure. Return the exit code and last output line.

    Graphify copies a curated graph into a dated folder before each overwrite. That is 11 MB a day
    of duplicate graph, and the git baseline plus the graph itself already cover a bad write.
    `QMD_TRUST_LOCAL_CONFIG`: post-commit runs have no terminal to approve this checkout's config.
    Skipping it silently embeds with default models instead of the configured ones.
    """
    runner = subprocess.run if run is None else run
    code, tail = 0, ""
    for command in commands:
        result = runner(
            list(command), capture_output=True, text=True, check=False, cwd=cwd, env=_command_environment(command)
        )
        code = result.returncode
        output = (result.stderr or result.stdout).strip()
        tail = output.splitlines()[-1] if output else ""
        if code:
            break
    return code, tail


def report(step: Step, seconds: float = 0.0, code: int = 0, tail: str = "") -> None:
    if step.skip:
        print(f"[SKIP] {step.name}: {step.skip}", flush=True)
    elif code:
        print(f"[FAIL] {step.name} {seconds:.1f} s exit {describe_exit(code)}: {tail}", flush=True)
    else:
        print(f"[OK] {step.name} {seconds:.1f} s", flush=True)


def lock_path(root: Path) -> Path:
    return project_cfg.SHARED_CACHE_DIR / "index-refresh.lock"


def log_path(root: Path) -> Path:
    return project_cfg.SHARED_LOGS_DIR / "index-refresh.log"


def acquire(lock: Path) -> bool:
    """Whether this process covers the lock. A lock older than the bound was abandoned by a killed run.

    the run that held it removed it between the
    failed touch and the read
    """
    lock.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            lock.touch(exist_ok=False)
            return True
        except FileExistsError:
            try:
                age = time.time() - lock.stat().st_mtime
            except OSError:
                continue
            if age < LOCK_STALE_SECONDS:
                return False
            lock.unlink(missing_ok=True)
    return False


def memory_lock_path(root: Path) -> Path:
    return project_cfg.SHARED_CACHE_DIR / "codebase-memory-refresh.lock"


def qmd_lock_path(root: Path) -> Path:
    return project_cfg.SHARED_CACHE_DIR / "qmd-refresh.lock"


def _state_path(root: Path) -> Path:
    return project_cfg.SHARED_CACHE_DIR / "index-refresh-state.json"


def _recently_started(name: str, root: Path) -> bool:
    """Whether this indexer started inside the coalesce window, so rapid commits share one rebuild."""
    try:
        data = json.loads(_state_path(root).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    value = data.get(name, 0) if isinstance(data, dict) else 0
    return isinstance(value, (int, float)) and time.time() - float(value) < COALESCE_SECONDS


def _record_start(name: str, root: Path) -> None:
    path = _state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data[name] = time.time()
    path.write_text(json.dumps(data), encoding="utf-8")


def start_background(name: str, flags: Sequence[str], root: Path, lock: Path) -> str:
    """Start one rebuild detached, so the commit returns first. Returns the run log path.

    the run says what it is in its own log, because
    the window it runs in has no text
    """
    log = log_path(root)
    log.parent.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-m", "scripts.tools.refresh_index", *flags, "--lock", str(lock)]
    command.append(root.as_posix())
    with log.open("ab") as sink:
        sink.write(f"[START] {name} {root.as_posix()} {time.strftime('%Y-%m-%d %H:%M:%S')}\n".encode())
        sink.flush()
        subprocess.Popen(
            command,
            cwd=root.as_posix(),
            stdin=subprocess.DEVNULL,
            stdout=sink,
            stderr=subprocess.STDOUT,
            **platform_api.background_process_options(),
        )
    return str(log)


def start_graphify(root: Path, lock: Path) -> str:
    """Start the architecture rebuild detached. Returns the run log path."""
    return start_background("graphify", ("--graphify-only",), root, lock)


def start_memory(root: Path, lock: Path) -> str:
    """Start the call graph rebuild detached. Returns the run log path."""
    return start_background("codebase-memory", ("--memory-only",), root, lock)


def start_qmd(root: Path, lock: Path) -> str:
    """Start the embedding rebuild detached. Returns the run log path."""
    return start_background("qmd", ("--qmd-only",), root, lock)


_STEP_ORDER = ("codebase-memory", "qmd", "graphify")
_STEP_LOCKS = {"codebase-memory": memory_lock_path, "qmd": qmd_lock_path, "graphify": lock_path}


def _wait_turn(name: str, root: Path, timeout: float = 600, lock_paths: dict[str, Path] | None = None) -> None:
    """Wait until every earlier rebuild's lock is gone, so detached jobs run one at a time.

    The parent takes all three locks before spawning, and each child releases its own at the end,
    so lock absence is the turn signal. A stale lock counts as abandoned after LOCK_STALE_SECONDS.
    """
    locks = lock_paths or {key: fn(root) for key, fn in _STEP_LOCKS.items()}
    deadline = time.monotonic() + timeout
    earlier = _STEP_ORDER[: _STEP_ORDER.index(name)] if name in _STEP_ORDER else ()
    for predecessor in earlier:
        lock = locks[predecessor]
        while lock.is_file() and time.monotonic() < deadline:
            try:
                age = time.time() - lock.stat().st_mtime
            except OSError:
                break
            if age >= LOCK_STALE_SECONDS:
                break
            time.sleep(1)


def run_background_step(name: str, commands: Commands, root: Path, lock: Path | None = None, *, run: Run = None) -> int:
    """Run one rebuild in this process and release the lock whoever ends it."""
    if lock is not None:
        _wait_turn(name, root)
    started = time.monotonic()
    try:
        code, tail = _run_commands(commands, root.as_posix(), run=run)
    finally:
        if lock is not None:
            lock.unlink(missing_ok=True)
    report(Step(name), time.monotonic() - started, code, tail)
    return code


def run_graphify(commands: Commands, root: Path, lock: Path | None = None, *, run: Run = None) -> int:
    """Run the architecture rebuild in this process."""
    return run_background_step("graphify", commands, root, lock, run=run)


def run_memory(commands: Commands, root: Path, lock: Path | None = None, *, run: Run = None) -> int:
    """Run the call graph rebuild in this process."""
    return run_background_step("codebase-memory", commands, root, lock, run=run)


def run_qmd(commands: Commands, root: Path, lock: Path | None = None, *, run: Run = None) -> int:
    """Run the embedding rebuild in this process."""
    return run_background_step("qmd", commands, root, lock, run=run)


def default_paths(root: Path) -> list[str]:
    """What to judge with no change set given: the last commit plus anything uncommitted.

    A branch with no upstream has nothing to compare against, so its last commit is the whole answer there
    an indexer must not fail a commit just because the branch is new.
    """
    uncommitted: list[str] = []
    try:
        uncommitted = file_sets.changed_since_upstream(root)
    except file_sets.NoUpstreamError:
        uncommitted = []
    return sorted(set(changes.committed_paths(root)) | set(uncommitted))


def _start_one(
    step: Step, lock: Path, start: Callable[[Path, Path], str], root: Path, started: list[str], force: bool = False
) -> None:
    """Report, coalesce, or start one detached rebuild, recording its display name when it launches."""
    if step.skip:
        report(step)
    elif not force and _recently_started(step.name, root):
        report(Step(step.name, skip="started recently"))
    elif not acquire(lock):
        report(Step(step.name, skip="a refresh is already running"))
    else:
        _record_start(step.name, root)
        started.append(f"{step.name} ({start(root, lock)})")


def refresh(paths: list[str] | None = None, root: Path | None = None, force: bool = False) -> int:
    """Start both rebuilds detached and report how each was started. A commit is never failed."""
    base = project_cfg.BASE_DIR if root is None else root
    for_commit = plan(default_paths(base) if paths is None else paths, base, force=force)
    started: list[str] = []
    _start_one(for_commit.memory, memory_lock_path(base), start_memory, base, started, force)
    qmd_step = Step("qmd", skip=for_commit.qmd_skip or "qmd not installed") if not for_commit.qmd else Step("qmd")
    _start_one(qmd_step, qmd_lock_path(base), start_qmd, base, started, force)
    graphify_step = Step("graphify", skip=for_commit.graphify_skip) if not for_commit.graphify else Step("graphify")
    _start_one(graphify_step, lock_path(base), start_graphify, base, started, force)
    if started:
        print(f"[START] background: {', '.join(started)}", flush=True)
    return 0


def display(part: str) -> str:
    """The display spelling of one folder key."""
    if part in DISPLAY_NAMES:
        return DISPLAY_NAMES[part]
    return part.replace("_", " ").title()


def name_for_path(source: str) -> str:
    """The taxonomy name of one source file's folder.

    the longest role prefix wins, so a deeper role beats its parent and a nested review
    folder uses the review role. Two folder levels after the role keep sibling engines
    apart. Structural buckets are skipped. A tracked file at the root has no role folder.
    """
    if not source:
        return "External"
    parts = [part for part in source.replace("\\", "/").split("/") if part]
    if parts and "." in parts[-1]:
        parts = parts[:-1]
    for depth in range(min(len(parts), 3), 0, -1):
        role = "/".join(parts[:depth])
        if role in ROLE_NAMES:
            rest = [part for part in parts[depth:] if part not in ("cases", "shared")][:2]
            detail = " ".join(display(part) for part in rest)
            if detail:
                return f"{ROLE_NAMES[role]}: {detail}"
            return ROOT_NAMES.get(role, ROLE_NAMES[role])
    return f"Repository: {display(parts[0])}" if parts else "Repository root"


def community_names(nodes: list[dict[str, Any]]) -> dict[int, str]:
    """One taxonomy name per community, from the folders its nodes come from."""
    sources: dict[int, list[str]] = {}
    for node in nodes:
        cid = node.get("community")
        source = node.get("source_file") or ""
        if cid is not None and source:
            sources.setdefault(int(cid), []).append(str(source))
    names: dict[int, str] = {}
    for cid, paths in sources.items():
        counts = Counter(name_for_path(path) for path in paths)
        ranked = counts.most_common(2)
        top, count = ranked[0]
        share = count / len(paths)
        second_share = ranked[1][1] / len(paths) if len(ranked) > 1 else 0.0
        names[cid] = top if share >= DOMINANT_SHARE or second_share < 0.3 else f"{top} + {ranked[1][0]}"
    return names


def label_graph(root: Path) -> int:
    """Name the graph's communities from the folder taxonomy, then regenerate report and wiki.

    the membership signature describes the previous labels.
    Cluster-only would call them stale
    """
    graph_path = (
        project_cfg.GRAPHIFY_GRAPH
        if root == project_cfg.BASE_DIR
        else root / project_cfg.GRAPHIFY_OUT_DIR.name / project_cfg.GRAPHIFY_GRAPH.name
    )
    labels_path = graph_path.with_name(".graphify_labels.json")
    if not graph_path.is_file():
        print(f"[FAIL] no graph at {graph_path}; run graphify first")
        return 1
    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    if not isinstance(graph, dict):
        raise ValueError("Expected a JSON object")
    labels = community_names(graph.get("nodes", []))
    body = json.dumps({str(k): v for k, v in sorted(labels.items())}, indent=2, ensure_ascii=False)
    labels_path.write_text(body + "\n", encoding="utf-8")
    labels_path.with_name(labels_path.name + ".sig").unlink(missing_ok=True)
    tool = _indexer_prefix("graphify")
    if not tool:
        print("[FAIL] graphify not installed")
        return 1
    commands = (
        (*tool, "cluster-only", root.as_posix(), "--no-label"),
        (*tool, "export", "wiki", "--graph", graph_path.as_posix(), "--labels", labels_path.as_posix()),
    )
    code, tail = _run_commands(commands, root.as_posix())
    print(f"[{'OK' if not code else 'FAIL'}] graphify labels: {len(labels)} communities {tail}")
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paths", nargs="*", help="Change set to judge. Default is HEAD's commit plus the tree.")
    parser.add_argument("--graphify-only", action="store_true", help="run the architecture rebuild here")
    parser.add_argument("--memory-only", action="store_true", help="run the call graph rebuild here")
    parser.add_argument("--qmd-only", action="store_true", help="run the embedding rebuild here")
    parser.add_argument("--labels", action="store_true", help="name communities from the folder taxonomy, no LLM")
    parser.add_argument(
        "--force", action="store_true", help="run every rebuild regardless of changed files or recent starts"
    )
    parser.add_argument("--lock", help="lock file this process removes when the rebuild ends")
    parser.add_argument("root", nargs="?", help="Repository root. Defaults to this checkout.")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else None
    if args.labels:
        return label_graph(root or project_cfg.BASE_DIR)
    if args.graphify_only:
        base = root or project_cfg.BASE_DIR
        commands = graphify_commands(_indexer_prefix("graphify"), base)
        return run_graphify(commands, base, Path(args.lock) if args.lock else None)
    if args.memory_only:
        base = root or project_cfg.BASE_DIR
        commands = memory_commands(_indexer_prefix("codebase-memory-mcp"), base)
        return run_memory(commands, base, Path(args.lock) if args.lock else None)
    if args.qmd_only:
        base = root or project_cfg.BASE_DIR
        bun, entry = qmd_tool()
        lock = Path(args.lock) if args.lock else None
        if not bun or not entry:
            report(Step("qmd", skip="bun not installed" if not bun else "qmd not installed"))
            if lock is not None:
                lock.unlink(missing_ok=True)
            return 0
        return run_qmd(qmd_commands(bun, entry), base, lock)
    return refresh(args.paths, root, force=args.force)


if __name__ == "__main__":
    raise SystemExit(main())
