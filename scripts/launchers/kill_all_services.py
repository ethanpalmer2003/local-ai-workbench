r"""Stop checkout-owned processes listening on project service ports.

Kobold RPC, Strata config, ComfyUI default.

Only interpreter/runtime wrappers can run project code while living outside
  the checkout. A document argument in a third-party app is not ownership.
"""

import argparse
import socket
from collections.abc import Callable, Mapping
from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import NamedTuple

import psutil

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.launchers import launch_util
from scripts.shared import consent
from scripts.shared.execution_context import execution_context
from scripts.shared.platform import api as platform_api

ROOT = project_cfg.BASE_DIR.resolve()
EXTRA_SERVICE_PORTS = {5551, 8080, 8188}
PROJECT_RUNTIMES = {project_cfg.exe_name(name).casefold() for name in ("python", "pythonw", "node", "uv")}
AGENT_MARKERS = (
    "coding_agent",
    "command-code",
    "@earendil-works/pi-coding-agent",
    "little-coder",
    "@nanocollective/nanocoder",
    "omp-windows-x64",
    "deepseek harness",
)

PortKey = tuple[str, int]
Ports = set[PortKey]
PortListeners = dict[int, Ports]
ListenerMap = dict[int | None, PortListeners]


class Listener(NamedTuple):
    """One process worth stopping, with the ports it holds."""

    name: str
    ports: Ports


class CandidateScan(NamedTuple):
    """What to stop, and the configured ports whose owner could not be read."""

    candidates: dict[int, Listener]
    unknown: Ports


class Remaining(NamedTuple):
    """One listener still holding a configured port, and whether this run chose to keep it."""

    pid: int | None
    name: str
    related: bool | None
    ports: Ports
    kept: bool


RemainingMap = dict[int, list[Remaining]]


def _agent_roots() -> list[Path]:
    """Install and state roots that belong to coding agents or their shared LLM."""
    roots = [
        project_cfg.FRAMEWORKS_DIR / "coding_agent",
        project_cfg.component("llamacpp").framework_dir,
        project_cfg.component("strata").framework_dir,
    ]
    for client in (
        coding_clients.PI_CLIENT,
        coding_clients.LITTLECODER_CLIENT,
        coding_clients.OHMYPI_CLIENT,
        coding_clients.NANOCODER_CLIENT,
    ):
        roots.extend((client.entry, client.agent_dir))
    roots.extend((coding_clients.DEEPSEEK_CLIENT.exe, coding_clients.DEEPSEEK_CLIENT.home))
    return [root.resolve() for root in roots]


def _agent_ports() -> set[int]:
    return {base_cfg.LLAMACPP_SERVICE.port, base_cfg.LLAMACPP_SERVICE.internal_port, coding_clients.STRATA_SERVICE.port}


def _is_agent_process(info: Mapping[str, object], roots: list[Path]) -> bool:
    """True when the listener belongs to a coding agent, llama.cpp or Strata."""
    cmdline = info.get("cmdline")
    values = [info.get("exe"), info.get("cwd"), *(cmdline if isinstance(cmdline, list) else [])]
    for value in values:
        if not isinstance(value, str) or not value:
            continue
        if any(marker in value.casefold() for marker in AGENT_MARKERS):
            return True
        path = Path(value.strip('"'))
        for root in roots:
            try:
                path.resolve().relative_to(root)
                return True
            except (OSError, RuntimeError, ValueError):
                continue
    return False


def _collect_ports(module: object, ports: set[int]) -> None:
    """Add every port a settings module names, at the top level or inside a settings record."""
    for name, value in vars(module).items():
        if not name.isupper():
            continue
        if is_dataclass(value):
            for field in fields(value):
                number = getattr(value, field.name)
                if "port" in field.name.lower() and type(number) is int and 0 < number < 65536:
                    ports.add(number)
        elif isinstance(value, dict):
            for key, number in value.items():
                if "port" in str(key).lower() and type(number) is int and 0 < number < 65536:
                    ports.add(number)
        elif name.endswith("_PORT") and type(value) is int and 0 < value < 65536:
            ports.add(value)


def _configured_ports() -> list[int]:
    """Collect configured service ports from the launcher config and the coding-agent settings."""
    ports = set(EXTRA_SERVICE_PORTS)
    for module in (base_cfg, profile_cfg, speech_cfg, coding_clients):
        _collect_ports(module, ports)
    return sorted(ports)


def _in_workspace(value: str | None) -> bool:
    if not value:
        return False
    try:
        Path(value).resolve().relative_to(ROOT)
        return True
    except (OSError, RuntimeError, ValueError):
        root = str(ROOT).replace("\\", "/").rstrip("/").casefold()
        text = value.strip('"').replace("\\", "/").casefold()
        return root + "/" in text


def _listener_map() -> ListenerMap:
    """Map PID -> local port -> active TCP listeners and UDP sockets."""
    result: ListenerMap = {}
    for connection in psutil.net_connections(kind="inet"):
        if not connection.laddr:
            continue
        if connection.type == socket.SOCK_STREAM and connection.status != psutil.CONN_LISTEN:
            continue
        if connection.type not in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
            continue
        protocol = "TCP" if connection.type == socket.SOCK_STREAM else "UDP"
        result.setdefault(connection.pid, {}).setdefault(connection.laddr.port, set()).add(
            (protocol, connection.laddr.port)
        )
    return result


class ProcessIdentity(NamedTuple):
    """A process's display name, whether it belongs to this workspace, and its raw info."""

    name: str
    related: bool | None
    info: dict[str, object]


def _process_identity(pid: int, *, process_factory: Callable[[int], object] | None = None) -> ProcessIdentity:
    """Third-party apps can carry a checkout document argument, or even cwd there.

    Only interpreter/runtime wrappers are project-owned outside the workspace.
    """
    process = (psutil.Process if process_factory is None else process_factory)(pid)
    info = process.as_dict(attrs=["name", "exe", "cmdline", "cwd"], ad_value=None)
    name = info.get("name") or info.get("exe") or f"PID {pid}"
    if not any((info.get("exe"), info.get("cwd"), info.get("cmdline"))):
        return ProcessIdentity(name, None, info)
    executable = info.get("exe") or next(iter(info.get("cmdline") or []), "")
    if _in_workspace(executable):
        return ProcessIdentity(name, True, info)
    if Path(executable).name.casefold() not in PROJECT_RUNTIMES:
        return ProcessIdentity(name, False, info)
    related = _in_workspace(info.get("cwd")) or any(_in_workspace(argument) for argument in (info.get("cmdline") or []))
    return ProcessIdentity(name, related, info)


def _process_details(pid: int, *, process_factory: Callable[[int], object] | None = None) -> tuple[str, bool | None]:
    name, related, _ = _process_identity(pid, process_factory=process_factory)
    return name, related


def _format_ports(ports: set[tuple[str, int]]) -> str:
    return ", ".join(f"{protocol}/{port}" for protocol, port in sorted(ports))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--non-agents",
        action="store_true",
        help="Stop non-agent services only. Keep coding agents, llama.cpp and Strata running.",
    )
    consent.flag(parser)
    return parser._parse_args()


def _report_context() -> int | None:
    """Print the execution token and refuse an environment that hides listeners."""
    context = execution_context()
    description, blocked = platform_api.execution_token_summary(context["host_token"])
    print(f"[INFO] Execution context: {description}")
    if blocked:
        print("[FAIL] Run from a normal terminal; the active sandbox can hide listeners and deny process termination.")
        return 2
    return None


def _collect_candidates(
    args: argparse.Namespace, configured: set[int], roots: list[Path], keep_ports: set[int]
) -> CandidateScan:
    """Checkout-owned listeners to stop, plus configured ports whose owner could not be read."""
    try:
        before = _listener_map()
    except psutil.AccessDenied as error:
        raise RuntimeError(f"Could not enumerate listening ports: {error}") from error

    candidates: dict[int, Listener] = {}
    unknown: Ports = set()
    for pid, listeners in before.items():
        bound = {(protocol, port) for port, endpoints in listeners.items() for protocol, _ in endpoints}
        if pid is None:
            unknown.update((protocol, port) for protocol, port in bound if port in configured)
            continue
        if args.non_agents and any(port in keep_ports for _, port in bound):
            print(f"[KEEP] agent stack · {_format_ports(bound)}", flush=True)
            continue
        try:
            name, related, info = _process_identity(pid)
        except psutil.NoSuchProcess:
            continue
        except (psutil.AccessDenied, psutil.ZombieProcess):
            unknown.update((protocol, port) for protocol, port in bound if port in configured)
            continue
        if related:
            if args.non_agents and _is_agent_process(info, roots):
                print(f"[KEEP] {name} PID {pid} · {_format_ports(bound)} (agent stack)", flush=True)
                continue
            candidates[pid] = Listener(name, bound)
        elif related is None:
            unknown.update((protocol, port) for protocol, port in bound if port in configured)
    return CandidateScan(candidates, unknown)


def _still_running(pid: int) -> bool:
    try:
        process = psutil.Process(pid)
        return process.is_running() and process.status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


def _terminate(
    candidates: dict[int, Listener],
    *,
    kill: Callable[[int], None] | None = None,
    alive: Callable[[int], bool] | None = None,
) -> None:
    stop = launch_util.kill_process_tree if kill is None else kill
    running = _still_running if alive is None else alive
    for pid, listener in sorted(candidates.items()):
        detail = _format_ports(listener.ports)
        stop(pid)
        if running(pid):
            print(f"[FAIL] {listener.name} PID {pid} · {detail}")
        else:
            print(f"[KILLED] {listener.name} PID {pid} · {detail}")


def _remaining_listeners(args: argparse.Namespace, roots: list[Path], keep_ports: set[int]) -> RemainingMap:
    remaining: RemainingMap = {}
    for pid, listeners in _listener_map().items():
        for port, endpoints in listeners.items():
            if pid is None:
                name, related, kept = "Unknown process", None, False
            else:
                try:
                    name, related, info = _process_identity(pid)
                    kept = bool(args.non_agents and (port in keep_ports or _is_agent_process(info, roots)))
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    name, related, kept = f"PID {pid}", None, False
            remaining.setdefault(port, []).append(
                Remaining(pid, name, related, {(protocol, port) for protocol, _ in endpoints}, kept)
            )
    return remaining


def _report_remaining(ports: list[int], remaining: RemainingMap, unknown: Ports) -> None:
    print("\n[INFO] Configured-port check:")
    for port in ports:
        listeners = remaining.get(port, [])
        if not listeners:
            print(f"[FREE] {port}")
            continue
        for listener in listeners:
            if listener.kept:
                label = "AGENT STACK (kept)"
            else:
                label = (
                    "STILL LISTENING"
                    if listener.related is True
                    else "UNRELATED PROCESS"
                    if listener.related is False
                    else "OWNER UNKNOWN"
                )
            owner = "?" if listener.pid is None else listener.pid
            print(f"[WARN] {port} {label}: {listener.name} PID {owner}")
    for protocol, port in sorted(unknown):
        if port not in remaining:
            print(f"[OK] {protocol}/{port} listener ended before owner details were available.")


def main() -> int:
    args = _parse_args()
    context_failure = _report_context()
    if context_failure is not None:
        return context_failure
    scope = "non-agent services" if args.non_agents else "every service owned by this checkout"
    if not consent.confirm(f"Stop {scope}", args.yes):
        return 1

    ports = _configured_ports()
    configured = set(ports)
    roots = _agent_roots() if args.non_agents else []
    keep_ports = _agent_ports() if args.non_agents else set()
    print(f"[INFO] Checking {len(ports)} ports + listeners")
    if args.non_agents:
        print("[INFO] Mode: non-agents only")
    try:
        candidates, unknown = _collect_candidates(args, configured, roots, keep_ports)
    except RuntimeError as error:
        print(f"[FAIL] {error}")
        return 2
    _terminate(candidates)

    remaining = _remaining_listeners(args, roots, keep_ports)
    _report_remaining(ports, remaining, unknown)
    remaining_related = any(
        related is True and not kept for values in remaining.values() for _, _, related, _, kept in values
    )
    return 1 if remaining_related or any(port in configured for _, port in unknown if port in remaining) else 0


if __name__ == "__main__":
    raise SystemExit(main())
