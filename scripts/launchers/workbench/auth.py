"""Workbench token, env-file and LAN address helpers."""

import ipaddress
import os
import secrets
import socket

from scripts.config import project_config as project_cfg

ENV_FILE = project_cfg.DATA_DIR / ".env"
LOGIN_PAGE = (
    b'<!doctype html><html lang="en"><head><meta charset="utf-8"><title></title>'
    b"<style>html,body{margin:0;min-height:100%;background:#11151c}</style></head><body><script>"
    b"(async()=>{const token=(prompt('Workbench token (WORKBENCH_TOKEN on the PC):')??'').trim();"
    b"if(!token)return;const login=await fetch('/api/token',{method:'POST',"
    b"headers:{'Content-Type':'application/json'},body:JSON.stringify({token})}).catch(()=>null);"
    b"if(!login||!login.ok)return;try{localStorage.setItem('workbench-token',token)}catch(_){}"
    b"location.reload()})();</script></body></html>"
)


def workbench_token_env() -> str:
    """The environment override for the workbench token, or an empty string when unset."""
    return os.environ.get("WORKBENCH_TOKEN", "")


def env_value(key: str) -> str:
    """A local setting from the process environment or the env file under DATA_DIR."""
    env = os.environ.get(key, "").strip()
    if env:
        return env
    if not ENV_FILE.is_file():
        return ""
    for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip().strip("\"'")
    return ""


def workbench_token() -> str:
    """The access token: `WORKBENCH_TOKEN` env wins, else the value in the env file under DATA_DIR."""
    env = workbench_token_env()
    if env:
        return env
    value = env_value("WORKBENCH_TOKEN")
    if value:
        return value
    text = ENV_FILE.read_text(encoding="utf-8", errors="replace") if ENV_FILE.is_file() else ""
    token = secrets.token_urlsafe(32)
    with ENV_FILE.open("a", encoding="utf-8") as stream:
        if text and not text.endswith("\n"):
            stream.write("\n")
        stream.write(f"WORKBENCH_TOKEN={token}\n")
    return token


def routable(address: str) -> bool:
    """Whether the address is a concrete local IPv4 address other machines can reach."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return not (parsed.is_loopback or parsed.is_unspecified)


def routed_lan_ip() -> str:
    """The local address selecting this machine's default route, or "" when there is none."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            address = probe.getsockname()[0]
        except OSError:
            return ""
    return address if routable(address) else ""


def lan_ip() -> str:
    """This machine's primary LAN address, or WORKBENCH_LAN_IP from env/data/.env when set.

    Debian-family hosts map the hostname to 127.0.1.1, which other machines cannot reach.
    """
    override = env_value("WORKBENCH_LAN_IP")
    if override:
        return override
    try:
        hostname_ip = socket.gethostbyname(socket.gethostname())
    except OSError:
        return socket.gethostname()
    if routable(hostname_ip):
        return hostname_ip
    return routed_lan_ip() or hostname_ip
