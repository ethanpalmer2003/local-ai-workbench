"""Static definitions for harness browser gateways and CLI-only harnesses."""

from dataclasses import dataclass

from scripts.config.coding_agent import clients as agent_clients
from scripts.download.frameworks.framework_catalog import active_harness_ids
from scripts.launchers.coding_agent import pi_web

LOGIN_PAGE = (
    b'<!doctype html><html lang="en"><head><meta charset="utf-8"><title></title>'
    b"<style>html,body{margin:0;min-height:100%;background:#11151c}</style></head><body><script>"
    b"(async()=>{const token=(prompt('Workbench token (WORKBENCH_TOKEN on the PC):')??'').trim();"
    b"if(!token)return;const login=await fetch('/api/token',{method:'POST',"
    b"headers:{'Content-Type':'application/json'},body:JSON.stringify({token})}).catch(()=>null);"
    b"if(!login||!login.ok)return;try{localStorage.setItem('workbench-token',token)}catch(_){}"
    b"location.reload()})();</script></body></html>"
)


@dataclass(frozen=True)
class HarnessWeb:
    """One harness browser interface behind a token-gated gateway port."""

    id: str
    label: str
    gateway_port: int
    upstream_port: int | None
    note: str


_ACTIVE_HARNESSES = active_harness_ids()
ALL_WEB_HARNESSES: tuple[HarnessWeb, ...] = (
    HarnessWeb("freehand", "FreeHand", 5100, None, "FreeHand web UI"),
    HarnessWeb("pi", "Pi", 5102, pi_web.WEB_PORTS["pi"], "Pi Web UI (pi-web on Bun)"),
    HarnessWeb("oppi", "Oppi", 5103, pi_web.WEB_PORTS["oppi"], "Oppi Web UI (pi-web on Bun)"),
)
ALL_NO_WEB_HARNESSES: tuple[tuple[str, str, str, str], ...] = (
    ("codex", "Codex", "Terminal / app", "No browser UI; starts a Codex console on the PC"),
)
WEB_HARNESSES: tuple[HarnessWeb, ...] = tuple(row for row in ALL_WEB_HARNESSES if row.id in _ACTIVE_HARNESSES)
INACTIVE_WEB_HARNESSES: tuple[HarnessWeb, ...] = tuple(
    row for row in ALL_WEB_HARNESSES if row.id not in _ACTIVE_HARNESSES
)
NO_WEB_HARNESSES: tuple[tuple[str, str, str, str], ...] = tuple(
    row for row in ALL_NO_WEB_HARNESSES if row[0] in _ACTIVE_HARNESSES
)
INACTIVE_NO_WEB_HARNESSES: tuple[tuple[str, str, str, str], ...] = tuple(
    row for row in ALL_NO_WEB_HARNESSES if row[0] not in _ACTIVE_HARNESSES
)
CLI_IDS = frozenset(item[0] for item in NO_WEB_HARNESSES)
WEB_MANAGED_KEYS = {"pi": ("pi-web", "pi-sessiond"), "oppi": ("oppi-web", "oppi-sessiond")}
DEFAULT_HARNESSES = {"local": agent_clients.DEFAULT_LOCAL_HARNESS, "nonlocal": agent_clients.DEFAULT_NONLOCAL_HARNESS}
START_ACTIONS: tuple[str, ...] = ("start_local", "start_nonlocal")
ROUTES = {"start_local": "local", "start_nonlocal": "nonlocal"}
