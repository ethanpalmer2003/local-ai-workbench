"""Workbench RAM/VRAM consumer payload with listener and model roles labeled."""

import os
from typing import Any

from scripts.launchers import launch_util
from scripts.launchers.runtime import memory_consumers
from scripts.launchers.workbench import cache, endpoints, ui_metadata


def memory_consumers_view() -> dict[str, Any]:
    """RAM and VRAM consumers with Workbench listeners and model processes labeled."""
    return cache.cached("memory-consumers", 15, _build_memory_consumers)


def _build_memory_consumers() -> dict[str, Any]:
    labels = ui_metadata.ui_metadata().get("service_labels", {})
    service_endpoints = endpoints.SERVICE_ENDPOINTS
    ports = sorted(
        {port for endpoint in service_endpoints.values() for port in (endpoint.port, endpoint.internal_port) if port}
    )
    pids_by_port = launch_util.listening_pids_by_port(ports)
    roles: dict[int, str] = {}
    for service_id, endpoint in service_endpoints.items():
        label = str(labels.get(service_id, service_id))
        for pid in pids_by_port.get(endpoint.port, []):
            roles.setdefault(int(pid), f"{label} listener")
        if endpoint.internal_port is not None:
            for pid in pids_by_port.get(endpoint.internal_port, []):
                roles.setdefault(int(pid), f"{label} model")
    return memory_consumers.usage(workbench_pid=os.getpid(), roles=roles)
