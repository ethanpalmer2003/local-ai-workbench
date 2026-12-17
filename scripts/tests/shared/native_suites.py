"""Shared guard for native (VRAM) suites: refuse existing sessions and pin the policy.

every test belongs to one suite: the model-free run, or a
native one that starts real processes
"""

import os
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager

from scripts.config import launcher_base as base_cfg
from scripts.config.shared.test_plans import TEST_SUITES
from scripts.launchers import launch_util
from scripts.launchers.kill_all_services import _configured_ports

SUITES = TEST_SUITES


def service_ports(ports: Iterable[int] | None = None) -> list[int]:
    return sorted({int(port) for port in (_configured_ports() if ports is None else ports)})


def existing_sessions(
    ports: Iterable[int] | None = None,
    *,
    listening: Callable[[int], list[int]] | None = None,
    describe: Callable[[int], str] | None = None,
) -> list[str]:
    finder = launch_util.listening_process_ids if listening is None else listening
    namer = launch_util.describe_process if describe is None else describe
    sessions = []
    for port in service_ports(ports):
        for pid in finder(port):
            sessions.append(f"port {port} pid {pid} ({namer(pid)})")
    return sessions


def refuse_existing_sessions(
    ports: Iterable[int] | None = None,
    *,
    listening: Callable[[int], list[int]] | None = None,
    describe: Callable[[int], str] | None = None,
) -> None:
    sessions = existing_sessions(ports, listening=listening, describe=describe)
    if sessions:
        raise RuntimeError(
            "Native tests refuse to stop an existing session; close it first:\n  " + "\n  ".join(sessions)
        )


@contextmanager
def native_policy() -> Iterator[None]:
    """Native suites never replace a listener: occupied ports are an error, not a kill.

    The env var carries the same policy into worker and probe subprocesses.
    """
    previous = base_cfg.LAUNCH.existing_service_policy
    previous_env = os.environ.get("AI_EXISTING_SERVICE_POLICY")
    previous_browser = os.environ.get("AI_NO_BROWSER")
    base_cfg.LAUNCH.existing_service_policy = base_cfg.ExistingServicePolicy.ERROR
    os.environ["AI_EXISTING_SERVICE_POLICY"] = base_cfg.ExistingServicePolicy.ERROR.value
    os.environ["AI_NO_BROWSER"] = "1"
    try:
        yield
    finally:
        base_cfg.LAUNCH.existing_service_policy = previous
        if previous_env is None:
            os.environ.pop("AI_EXISTING_SERVICE_POLICY", None)
        else:
            os.environ["AI_EXISTING_SERVICE_POLICY"] = previous_env
        if previous_browser is None:
            os.environ.pop("AI_NO_BROWSER", None)
        else:
            os.environ["AI_NO_BROWSER"] = previous_browser
