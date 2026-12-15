"""Shared Strata benchmark runtime config copying."""

from pathlib import Path
from typing import Any

from scripts.config.coding_agent import clients as coding_clients
from scripts.config.strata import connections


def runtime_config(
    source: connections.StrataConnection,
    log_path: Path,
    *,
    api_key: str | None = None,
    reasoning_off: bool = False,
    strip_vision: bool = False,
) -> dict[str, Any]:
    """Copy a saved Strata config for one benchmark run, with the benchmark port and log path."""
    data: dict[str, Any] = {
        **source.config,
        "host": "127.0.0.1",
        "port": coding_clients.STRATA_SERVICE.port,
        "open_browser": False,
        "log": str(log_path),
    }
    if api_key is not None:
        data["api_key"] = api_key
    if reasoning_off:
        data["reasoning_effort"] = "none"
        data["reasoning_budget_tokens"] = 0
    for key in ("mcp_servers", "mcpServers", "mcp"):
        data.pop(key, None)
    if strip_vision:
        data.pop("vision", None)
        data["args"] = [value for value in data["args"] if value != "--vision"]
    return data
